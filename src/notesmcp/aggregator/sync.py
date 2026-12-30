"""Sync orchestration: one run per source at a time, staleness, rebuild, webhook dispatch."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._stub import is_unconfigured
from notesmcp.aggregator.events import EventBus
from notesmcp.aggregator.hook_runner import HookRunner
from notesmcp.aggregator.locks import LockRegistry
from notesmcp.aggregator.people import PeopleCollaborator
from notesmcp.aggregator.source_card import SourceCard, SourceState
from notesmcp.core.clock import Clock
from notesmcp.core.errors import NotConfiguredError, RateLimitFloorReached, describe_failure
from notesmcp.core.models import is_local
from notesmcp.hooks.contract import SyncFinished
from notesmcp.providers.contract import (
    HealthCheck,
    SourceProvider,
    SyncResult,
    SyncState,
    WebhookAcceptingSource,
    WebhookResult,
)
from notesmcp.registry import lookup
from notesmcp.registry.spec import Capability

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)

MAX_PARALLEL_SYNCS = 4


# Cooldown between on-access syncs scheduled per source. Prevents refresh-mash
# from queuing redundant syncs behind the source's run lock.
ON_ACCESS_KICK_THROTTLE_SECS = 10
# How long shutdown lets running syncs and their hooks finish before it cancels them.
SHUTDOWN_DRAIN_SECS = 5.0
# A sync run's own budget covers new changes; this caps the whole run, deletion sweeps included.
SYNC_RUN_LIMIT_S = 15 * 60
# A source reads stale once it has missed this many stale budgets in a row.
_MISSED_CYCLES = 2


@dataclass(frozen=True, slots=True)
class SourceStatus:
    """A source's sync state and its item count, for the one view that shows both."""

    state: SyncState
    items_total: int


def _duration(seconds: float) -> str:
    return f"{seconds / 60:g} minutes" if seconds >= 60 else f"{seconds:g} seconds"


class SyncCollaborator:
    """Owns sync scheduling, per-source locking, staleness kicks, webhook dispatch."""

    def __init__(
        self,
        *,
        cache: UnifiedCache,
        sources: dict[str, SourceProvider],
        settings: Settings,
        credential_store: CredentialStore,
        clock: Clock,
        locks: LockRegistry,
        events: EventBus,
        hooks: HookRunner,
        people: PeopleCollaborator,
        after_changes: Callable[[], None] = lambda: None,
    ) -> None:
        self._cache = cache
        # Told after a sync that changed items, once their change-log rows are stored.
        self._after_changes = after_changes
        self._people = people
        self._sources = sources
        self._settings = settings
        self._credential_store = credential_store
        self._clock = clock
        # Writes take ``locks``; a sync run takes only its own lock, so a write never waits for one.
        self._locks = locks
        self._run_locks = LockRegistry()
        self._events = events
        self._hooks = hooks
        # One SQLite writer: at most this many provider syncs write at the same moment.
        self._sync_slots = asyncio.Semaphore(MAX_PARALLEL_SYNCS)
        # On-access kick bookkeeping: throttle timestamps (advanced only when a stale source is
        # scheduled) and strong refs to the fire-and-forget tasks.
        self._last_on_access_kick: dict[str, datetime] = {}
        self._on_access_tasks: set[asyncio.Task[Any]] = set()
        # The sync running now for each source, with the source object it runs on.
        self._syncs_in_flight: dict[str, tuple[Any, asyncio.Future[SyncResult]]] = {}

    def is_configured(self, name: str) -> bool:
        src = self._sources.get(name)
        return src is not None and not is_unconfigured(src)

    def identity_for(self, name: str) -> str:
        """Who this server is on ``name`` (empty for an unknown source)."""
        source = self._sources.get(name)
        return source.identity if source is not None else ""

    def _require(self, name: str) -> SourceProvider:
        if name not in self._sources:
            raise NotConfiguredError(name)
        return self._sources[name]

    async def resolve_credential(self, source: str, key: str) -> str | None:
        """One credential field of ``source``, environment first (the webhook secret)."""
        if source not in self._sources:
            return None
        try:
            field = self._sources[source].CREDENTIAL_SCHEMA.field(key)
        except KeyError:
            return None
        from notesmcp.credentials.resolver import resolve

        return await resolve(
            field,
            source=source,
            store=self._credential_store,
            configured=self._settings.configured_credential,
        )

    async def list_sources(self, *, with_counts: bool = True) -> list[SourceCard]:
        """One card per source; ``with_counts=False`` skips the per-source assigned-to-me count."""
        totals = await self._cache.count_items_by_source(include_archived=False)
        assigned = (
            await self._cache.count_items_by_source(
                assigned_to_me=True, done=False, include_archived=False
            )
            if with_counts
            else {}
        )
        now = self._clock()
        cards: list[SourceCard] = []
        for name, source in self._sources.items():
            status = source.sync_state()
            last = status.last_sync_at
            cards.append(
                SourceCard(
                    name=name,
                    identity=self.identity_for(name),
                    is_remote=source.is_remote,
                    # Counted from the shared cache, so a source that is not connected (no live
                    # provider status) still reports the items it synced before.
                    items_total=totals.get(name, 0),
                    assigned_to_me=assigned.get(name, 0),
                    last_sync_at=last,
                    last_sync_age_secs=int((now - last).total_seconds()) if last else None,
                    state=self.source_state(name, source, status, now=now),
                    error=status.last_error,
                    unconfigured=is_unconfigured(source),
                    warnings=status.warnings,
                    ratelimit_remaining=status.ratelimit_remaining,
                    ratelimit_resets_at=status.ratelimit_resets_at,
                    next_retry_after=status.next_retry_after,
                )
            )
        return cards

    def source_health(self) -> dict[str, SourceState]:
        """Each remote source's state, from memory: no query, for readiness and health."""
        now = self._clock()
        return {
            name: self.source_state(name, source, source.sync_state(), now=now)
            for name, source in self._sources.items()
            if source.is_remote
        }

    async def source_status(self, name: str) -> SourceStatus:
        state = self._require(name).sync_state()
        # Same count as the list_sources card: archived items are not part of a source's total.
        total = await self._cache.count_items(source=name, include_archived=False)
        return SourceStatus(state=state, items_total=total)

    async def source_health_check(self, name: str) -> HealthCheck:
        return await self._require(name).health_check()

    async def aclose(self, *, drain_secs: float = SHUTDOWN_DRAIN_SECS) -> None:
        """Close every source, after running syncs and their hooks finish or ``drain_secs`` pass.

        What is still running at the deadline is cancelled; each source closes under its lock.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + drain_secs
        pending: list[asyncio.Future[Any]] = [
            *self._on_access_tasks,
            *(future for _, future in self._syncs_in_flight.values()),
        ]
        if pending:
            _, unfinished = await asyncio.wait(pending, timeout=drain_secs)
            for task in unfinished:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if unfinished:
                logger.warning("shutdown_cancelled_syncs", extra={"count": len(unfinished)})
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout_at(deadline):
                await self._hooks.drain()
        await self._hooks.aclose()
        for name, source in list(self._sources.items()):
            async with self._holding_source(name):
                await safe_close(source)

    async def sync_source(self, name: str, *, join_running: bool = False) -> SyncResult:
        """Sync ``name``. ``join_running`` shares a sync already under way instead of queueing one.

        Automatic triggers (the background tick, on-access kicks) join; a person's "Sync now"
        always runs its own, so it sees changes made upstream since the earlier one began.
        """
        if name not in self._sources:
            raise NotConfiguredError(name)
        return await self._run_sync(name, join_running=join_running)

    def sync_all_targets(self) -> list[str]:
        """The sources ``sync_all`` runs: every remote one (local has nothing to pull)."""
        return [n for n, s in self._sources.items() if s.is_remote]

    async def sync_all(self) -> dict[str, SyncResult]:
        targets = self.sync_all_targets()
        outcomes = await asyncio.gather(
            *(self._run_sync(n) for n in targets), return_exceptions=True
        )
        results: dict[str, SyncResult] = {}
        for name, outcome in zip(targets, outcomes, strict=True):
            if isinstance(outcome, RateLimitFloorReached):
                outcome = SyncResult(
                    items_upserted=0,
                    items_deleted=0,
                    duration_ms=0,
                    outcome="skipped_ratelimit",
                    error=f"{outcome.remaining} requests left, floor is {outcome.floor}",
                )
            elif isinstance(outcome, BaseException):
                raise outcome
            results[name] = outcome
        return results

    async def rebuild_source(self, name: str) -> None:
        """Rebuild one source in place: drain in-flight syncs, close old, swap new."""
        from notesmcp.aggregator.build import build_sources

        if name not in self._sources:
            raise NotConfiguredError(name)
        async with self._holding_source(name):
            new = await build_sources(
                names=[name],
                cache=self._cache,
                settings=self._settings,
                credential_store=self._credential_store,
                clock=self._clock,
            )
            old = self._sources[name]
            await self._cache.clear_sync_checkpoints(name)
            await safe_close(old)
            self._sources[name] = new[name]
            # New credentials passed their check, so the old error no longer describes the source.
            last_sync_at, _error = await self._cache.get_source_sync_state(name)
            await self._cache.set_source_sync_state(
                name, last_sync_at=last_sync_at, last_error=None
            )
            await self._restore_state(name)
            logger.info("rebuilt_source", extra={"source": name})

    def stale_secs_for(self, name: str) -> int:
        """Staleness budget from the provider's SyncPolicy or its set flat field.

        Local storage never goes stale; an explicit 0 setting turns background sync off; an
        unregistered name is a ``ConfigError``.
        """
        if is_local(name):
            return 0
        return self._settings.stale_secs(name)

    def is_stale_at(self, name: str, status: SyncState, *, now: datetime) -> bool:
        """True if `status.last_sync_at` is older than the source's stale budget.

        Sources with no configured budget or no prior successful sync are
        treated as stale so the first access kicks an initial sync.
        """
        stale_secs = self.stale_secs_for(name)
        if stale_secs <= 0:
            return False
        last = status.last_sync_at
        if last is None:
            return True
        return (now - last).total_seconds() >= stale_secs

    def source_state(
        self, name: str, source: SourceProvider, status: SyncState, *, now: datetime
    ) -> SourceState:
        """The one definition of a source's state, read by cards, readiness, metrics and agents.

        Stale means a whole sync cycle was missed (older than twice the budget): between timer
        ticks a healthy source is routinely a little past its budget.
        """
        if is_unconfigured(source):
            return "not_configured"
        if status.last_error:
            return "failing"
        if not source.is_remote:
            return "ok"
        last = status.last_sync_at
        if last is None:
            return "never_synced"
        budget = self.stale_secs_for(name)
        if budget > 0 and (now - last).total_seconds() >= _MISSED_CYCLES * budget:
            return "stale"
        return "ok"

    def due_sources(self, now: datetime) -> list[str]:
        """Configured remote sources older than their stale budget: the one staleness rule.

        Read by the background timer and the on-access kick; a budget of 0 turns syncing off.
        """
        return [
            name
            for name, source in list(self._sources.items())
            if not is_local(name)
            and self.is_configured(name)
            and self.is_stale_at(name, source.sync_state(), now=now)
        ]

    async def kick_stale_syncs(self) -> list[str]:
        """Schedule fire-and-forget syncs for every stale remote source.

        Called on access by ``agent_context``; pages rely on the background timer.
        Non-blocking: returns immediately with the names of sources actually
        scheduled. Throttled per source by `ON_ACCESS_KICK_THROTTLE_SECS`.
        Skips `local`, unconfigured stubs, and sources without credentials.
        """
        now = self._clock()
        scheduled: list[str] = []
        # A fresh source does not advance the throttle: it stays re-checkable at once. Nothing
        # here awaits, so a concurrent caller sees the stamp set below.
        for name in self.due_sources(now):
            last_kick = self._last_on_access_kick.get(name)
            if (
                last_kick is not None
                and (now - last_kick).total_seconds() < ON_ACCESS_KICK_THROTTLE_SECS
            ):
                continue
            self._last_on_access_kick[name] = now
            task = asyncio.create_task(self._on_access_sync(name))
            self._on_access_tasks.add(task)
            task.add_done_callback(self._on_access_tasks.discard)
            scheduled.append(name)
            logger.info("on_access_sync_scheduled", extra={"source": name, "trigger": "on_access"})
        return scheduled

    async def _on_access_sync(self, name: str) -> None:
        """Run `sync_source` for an on-access kick, swallowing failures."""
        try:
            await self.sync_source(name, join_running=True)
        except RateLimitFloorReached as e:
            logger.info(
                "on_access_sync_skipped_ratelimit",
                extra={
                    "source": name,
                    "trigger": "on_access",
                    "remaining": e.remaining,
                    "floor": e.floor,
                },
            )
        except Exception:
            logger.warning(
                "on_access_sync_failed",
                extra={"source": name, "trigger": "on_access"},
                exc_info=True,
            )

    def spawn_on_access_sync(self, name: str) -> None:
        """Fire-and-forget an on-access sync; strong-refs the task locally."""
        task = asyncio.create_task(self._on_access_sync(name))
        self._on_access_tasks.add(task)
        task.add_done_callback(self._on_access_tasks.discard)

    async def _run_sync(self, name: str, *, join_running: bool = False) -> SyncResult:
        """Run a sync of ``name``; with ``join_running``, share one already running for it."""
        source = self._sources[name]
        running = self._syncs_in_flight.get(name)
        if not join_running or running is None or running[0] is not source:
            future = asyncio.ensure_future(self._run_sync_once(name))
            running = (source, future)
            self._syncs_in_flight[name] = running
            future.add_done_callback(lambda done: self._forget_sync(name, done))
        return await asyncio.shield(running[1])

    def _forget_sync(self, name: str, done: asyncio.Future[SyncResult]) -> None:
        entry = self._syncs_in_flight.get(name)
        if entry is not None and entry[1] is done:
            del self._syncs_in_flight[name]

    async def _run_sync_once(self, name: str) -> SyncResult:
        result = await self._sync_locked(name)
        if result.outcome != "not_configured":
            # Taken before anything else can run: the lock was just released, nothing awaited.
            changes = self._cache.get_source_store(name).take_changes()
            self._hooks.dispatch(SyncFinished(name, result.outcome, changes, self._clock()))
            if changes:
                self._after_changes()
        if result.outcome == "ok":
            await self._people.refresh_source(name)
        return result

    @asynccontextmanager
    async def _holding_source(self, name: str) -> AsyncIterator[None]:
        """No sync run and no write of ``name`` while the provider object is swapped or closed."""
        async with self._run_locks[name], self._locks[name]:
            yield

    async def _sync_locked(self, name: str) -> SyncResult:
        async with self._run_locks[name]:
            # Read inside the lock: a rebuild holding it swaps the provider and closes the old one.
            source = self._sources[name]
            if is_unconfigured(source):
                logger.debug("source_skipped_unconfigured", extra={"source": name})
                return SyncResult(
                    items_upserted=0,
                    items_deleted=0,
                    duration_ms=0,
                    outcome="not_configured",
                    error="source is not configured",
                )
            floor = self._settings.ratelimit_floor(name)
            if floor > 0:
                status = source.sync_state()
                remaining = status.ratelimit_remaining
                if remaining is not None and below_ratelimit_floor(
                    status, floor, now=self._clock()
                ):
                    raise RateLimitFloorReached(source=name, remaining=remaining, floor=floor)
            t0 = datetime.now(UTC)
            # Use "source" rather than "name" — "name" collides with the
            # built-in LogRecord.name attribute and logging will reject it.
            logger.info("source_sync_start", extra={"source": name})
            store = self._cache.get_source_store(name)
            limit = asyncio.timeout(SYNC_RUN_LIMIT_S)
            store.begin_run()
            try:
                async with self._sync_slots, limit:
                    result = await source.sync(since=None, identity=self.identity_for(name) or None)
            except Exception as exc:
                duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
                # logger.exception captures the traceback; surfaces programming bugs
                # while the catch still prevents asyncio.gather cascade-cancel in sync_all.
                logger.exception(
                    "source_sync_failed",
                    extra={"source": name, "duration_ms": duration_ms},
                )
                # Without this the source's own status says "no error" and its card stays green.
                source.note_sync_failure(
                    f"The sync did not finish within {_duration(SYNC_RUN_LIMIT_S)}."
                    if limit.expired()
                    else describe_failure(exc, what="sync")
                )
                await self._persist_state(name)
                return SyncResult(
                    items_upserted=0,
                    items_deleted=0,
                    duration_ms=duration_ms,
                    outcome="failed",
                    error=type(exc).__name__,
                )
            finally:
                store.end_run()
            logger.info(
                "source_sync_finish",
                extra={
                    "source": name,
                    "duration_ms": result.duration_ms,
                    "items_upserted": result.items_upserted,
                    "outcome": result.outcome,
                },
            )
            await self._persist_state(name)
            # Only a complete run has rewritten every edge, so only then is "unreferenced" true.
            if result.outcome == "ok" and (
                orphans := await self._cache.remove_orphan_placeholders(source=name)
            ):
                logger.info(
                    "orphan_placeholders_removed", extra={"source": name, "count": len(orphans)}
                )
            return result

    async def restore_sync_states(self) -> None:
        """Give every source the sync outcome persisted before the last restart."""
        for name in list(self._sources):
            await self._restore_state(name)

    async def _restore_state(self, name: str) -> None:
        if not self.is_configured(name):
            return
        last_sync_at, last_error = await self._cache.get_source_sync_state(name)
        if last_sync_at is not None or last_error is not None:
            self._sources[name].restore_sync_state(last_sync_at=last_sync_at, last_error=last_error)

    async def _persist_state(self, name: str) -> None:
        status = self._sources[name].sync_state()
        await self._cache.set_source_sync_state(
            name, last_sync_at=status.last_sync_at, last_error=status.last_error
        )

    async def handle_webhook_for(
        self, source: str, *, headers: Mapping[str, str], body: bytes
    ) -> WebhookResult:
        """Resolve the webhook secret and dispatch to the named provider.

        Registered sources inherit ``BaseSource.handle_webhook`` and reject a delivery they
        do not take, so callers need no provider-aware branching.
        """
        src = self._sources.get(source)
        if src is None:
            return WebhookResult(
                accepted=False,
                triggered_sync=False,
                changed_item_ids=[],
                detail=f"unknown source: {source}",
            )
        # The registry decides; every BaseSource has a handle_webhook that would refuse anyway.
        if not lookup.has_capability(source, Capability.WEBHOOK) or not isinstance(
            src, WebhookAcceptingSource
        ):
            return WebhookResult(
                accepted=False,
                triggered_sync=False,
                changed_item_ids=[],
                detail=f"source does not support webhooks: {source}",
            )
        webhook = lookup.get(source).webhook if lookup.is_registered(source) else None
        secret = await self.resolve_credential(source, webhook.secret_field) if webhook else None
        result: WebhookResult = await src.handle_webhook(headers=headers, body=body, secret=secret)
        return result


def below_ratelimit_floor(status: SyncState, floor: int, *, now: datetime) -> bool:
    """True while fewer than ``floor`` requests remain and the window has not reset yet.

    An unknown reset time keeps the source refused: only a passed reset lifts the floor.
    """
    remaining = status.ratelimit_remaining
    if remaining is None or remaining >= floor:
        return False
    resets_at = status.ratelimit_resets_at
    return resets_at is None or now < resets_at


async def safe_close(source: SourceProvider) -> None:
    try:
        await source.close()
    except Exception:
        logger.exception("source_close_failed")


__all__ = [
    "ON_ACCESS_KICK_THROTTLE_SECS",
    "SyncCollaborator",
    "below_ratelimit_floor",
    "safe_close",
]
