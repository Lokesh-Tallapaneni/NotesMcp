"""AggregatorService — the thing route layers hold a handle to.

Owns per-source asyncio.Lock for sync orchestration.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.errors import RateLimitFloorReached, ReadOnlyError
from notesmcp.aggregator.provider import (
    LOCAL_SOURCE,
    HealthCheck,
    HealthLight,
    SourceCard,
    SourceProvider,
    SourceStatus,
    SyncResult,
    WebhookAcceptingSource,
    WebhookResult,
    is_local,
)
from notesmcp.core.errors import (
    AdapterError,
    BlockedByDependenciesError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.ids import (
    ItemId,
    ProjectId,
    TagId,
    new_item_id,
    new_project_id,
    new_tag_id,
)
from notesmcp.core.models import (
    DEFAULT_LINK_TYPE,
    Item,
    ItemQuery,
    LinkType,
    Project,
    Tag,
    first_line,
    normalize_tag_name,
    validate_title,
)
from notesmcp.core.views import (
    ActivityEvent,
    ItemView,
    ReviewBuckets,
    SearchHit,
    TodayBuckets,
    classify_activity,
)

if TYPE_CHECKING:
    from notesmcp.aggregator.background_sync import BackgroundSync
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore

Clock = Callable[[], datetime]

# Cooldown between on-access syncs scheduled per source. Prevents refresh-mash
# from queuing redundant syncs behind the per-source lock.
ON_ACCESS_KICK_THROTTLE_SECS = 10

# Per-subscriber SSE queue size. Sized for one webhook burst per source plus
# headroom; slow consumers see drops logged rather than back-pressure on the
# publisher.
SSE_QUEUE_MAXSIZE = 64

# Hard cap on concurrent SSE subscribers — refuses new connections beyond this
# so a connection flood (or a ghost-subscriber accumulation) cannot exhaust
# memory.
MAX_SSE_SUBSCRIBERS = 200


def _default_clock() -> datetime:
    return datetime.now(UTC)


def _coerce_link_type(value: LinkType | str) -> LinkType:
    """Accept either a LinkType member or its string value; raise ValidationError on miss."""
    if isinstance(value, LinkType):
        return value
    try:
        return LinkType(value)
    except ValueError as e:
        raise ValidationError(field="link_type", reason=f"unknown link_type: {value!r}") from e


logger = logging.getLogger(__name__)

# Caps on agent_context() bucket sizes — keeps the briefing payload bounded.
AGENT_CONTEXT_PRIMARY_CAP = 50
AGENT_CONTEXT_INBOX_CAP = 25
AGENT_CONTEXT_STALE_CAP = 25
AGENT_CONTEXT_RECENTLY_DONE_CAP = 10
AGENT_CONTEXT_STALE_MIN_AGE_DAYS = 14


@dataclass(frozen=True, slots=True)
class AgentContextCounts:
    overdue: int
    due_today: int
    inbox: int
    assigned_to_me: int
    stale: int
    sources_healthy: int
    sources_amber: int
    sources_red: int
    sources_grey: int


# Bulk-op response shapes — see bulk_snooze / bulk_archive / bulk_tag.
BULK_SKIPPED_REPORT_CAP = 50
# Max in-flight per-item ops inside one bulk call. Modest on purpose: each
# remote op still serializes on its provider's per-source lock; this mainly
# overlaps ops across DIFFERENT sources and the local-cache writes.
BULK_CONCURRENCY = 8
MAX_BULK_LIMIT = 1000


@dataclass(frozen=True, slots=True)
class BulkSkip:
    """One item that was skipped during a bulk operation."""

    item_id: str
    source: str
    reason: str


@dataclass(frozen=True, slots=True)
class BulkResult:
    """Outcome of a bulk_* operation. applied + skipped == matched."""

    matched: int
    applied: int
    skipped: int
    skipped_items: tuple[BulkSkip, ...]
    duration_ms: int


@dataclass(frozen=True, slots=True)
class AgentContext:
    """One-shot briefing across overdue / due-today / assigned / inbox / stale + source health."""

    generated_at: str
    overdue: tuple[Item, ...]
    due_today: tuple[Item, ...]
    snoozed_waking_today: tuple[Item, ...]
    recently_done: tuple[Item, ...]
    inbox: tuple[Item, ...]
    assigned_to_me: tuple[Item, ...]
    stale: tuple[Item, ...]
    sources: tuple[SourceCard, ...]
    counts: AgentContextCounts
    partial: bool = False


class AggregatorService:
    def __init__(
        self,
        *,
        cache: UnifiedCache,
        sources: dict[str, SourceProvider],
        settings: Settings,
        credential_store: CredentialStore,
        clock: Clock = _default_clock,
    ) -> None:
        self._cache = cache
        self._sources = sources
        self._settings = settings
        self._credential_store = credential_store
        self._clock = clock
        self._locks: dict[str, asyncio.Lock] = {n: asyncio.Lock() for n in sources}
        self._background_sync: BackgroundSync | None = None
        # On-access kick bookkeeping: throttle timestamps + strong refs to
        # fire-and-forget tasks (mirrors DashboardService._bg_tasks).
        # `_kick_pending` is the in-flight set — a concurrent caller observes
        # it and skips, so the throttle timestamp itself only advances when
        # a stale source actually gets scheduled.
        self._last_on_access_kick: dict[str, datetime] = {}
        self._kick_pending: set[str] = set()
        self._on_access_tasks: set[asyncio.Task[Any]] = set()
        # SSE event bus: per-subscriber bounded queue, fanned out from
        # publish_event. In-memory and per-process — multi-worker deployments
        # would need a broker, but the dashboard is single-worker today.
        self._event_subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    @property
    def sources(self) -> dict[str, SourceProvider]:
        """Read-only view of registered sources for background workers."""
        return self._sources

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def cache(self) -> UnifiedCache:
        """The shared UnifiedCache backing every registered source."""
        return self._cache

    @property
    def credential_store(self) -> CredentialStore:
        """Credential store used to resolve and persist per-source secrets."""
        return self._credential_store

    def iter_sources(self) -> Iterable[tuple[str, SourceProvider]]:
        """Iterate (name, provider) pairs over every registered source."""
        return self._sources.items()

    def event_subscriber_count(self) -> int:
        """Current count of connected SSE event subscribers."""
        return len(self._event_subscribers)

    async def close_adapter(self) -> None:
        """Close every registered source provider that exposes ``close``."""
        for src in self._sources.values():
            await _safe_close(src)

    def start_background_sync(self) -> None:
        """Start the periodic background sync ticker. Idempotent."""
        from notesmcp.aggregator.background_sync import BackgroundSync

        if self._background_sync is not None:
            return
        self._background_sync = BackgroundSync(service=self)
        self._background_sync.start()

    async def stop_background_sync(self) -> None:
        """Cancel the ticker and wait for the task to finish. Idempotent."""
        if self._background_sync is None:
            return
        await self._background_sync.stop()
        self._background_sync = None

    def has_source(self, name: str) -> bool:
        return name in self._sources

    def is_configured(self, name: str) -> bool:
        """True if `name` is registered with real credentials, not a stub."""
        src = self._sources.get(name)
        return src is not None and not isinstance(src, UnconfiguredSource)

    def get_source(self, name: str) -> SourceProvider | None:
        """Lookup a registered provider by name; None if unknown."""
        return self._sources.get(name)

    def require_source(self, name: str) -> SourceProvider:
        """Return the registered source, or raise AdapterError if unknown."""
        if name not in self._sources:
            raise AdapterError(backend=name, message=f"{name} source not configured")
        return self._sources[name]

    # --- credentials passthrough ----------------------------------------

    async def resolve_credential(self, source: str, key: str) -> str | None:
        """Read a single credential field via env-wins for the named source.

        Used by the webhook route to fetch ``webhook_secret`` without exposing
        the store directly to the transport layer.
        """
        if source not in self._sources:
            return None
        src = self._sources[source]
        schema = src.CREDENTIAL_SCHEMA
        try:
            field = schema.field(key)
        except KeyError:
            return None
        from notesmcp.credentials.resolver import resolve

        return await resolve(field, source=source, store=self._credential_store)

    # --- SSE event bus --------------------------------------------------

    async def publish_event(self, event: dict[str, Any]) -> None:
        """Broadcast an event to every connected SSE subscriber.

        Non-blocking: a full subscriber queue logs a warning and drops the
        event for that subscriber so a slow client cannot stall the publisher.
        """
        for q in list(self._event_subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning(
                    "sse_subscriber_slow",
                    extra={"queue_size": q.qsize(), "dropped_event_type": event.get("type")},
                )

    @asynccontextmanager
    async def subscribe_events(self) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        """Yield a per-connection event queue; the queue is unregistered on exit."""
        if len(self._event_subscribers) >= MAX_SSE_SUBSCRIBERS:
            raise AdapterError(
                backend="aggregator",
                message=(
                    f"sse subscriber cap reached ({MAX_SSE_SUBSCRIBERS}); refusing new subscriber"
                ),
            )
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=SSE_QUEUE_MAXSIZE)
        self._event_subscribers.add(q)
        try:
            yield q
        finally:
            self._event_subscribers.discard(q)

    # --- webhook dispatch ----------------------------------------------

    async def handle_webhook_for(
        self, source: str, *, headers: Mapping[str, str], body: bytes
    ) -> WebhookResult:
        """Resolve the webhook secret and dispatch to the named provider.

        Providers that don't implement `handle_webhook` (or raise
        ``NotImplementedError`` from a stub) surface a uniform accepted=False
        result so callers don't need provider-aware branching.
        """
        src = self._sources.get(source)
        if src is None:
            return WebhookResult(
                accepted=False,
                triggered_sync=False,
                changed_item_ids=[],
                detail=f"unknown source: {source}",
            )
        # F11: narrow via capability protocol instead of trusting the
        # optional method to exist. A source that lacks handle_webhook is
        # simply not a WebhookAcceptingSource; the receiver route reports
        # accepted=False and no runtime AttributeError surfaces.
        if not isinstance(src, WebhookAcceptingSource):
            return WebhookResult(
                accepted=False,
                triggered_sync=False,
                changed_item_ids=[],
                detail=f"source does not support webhooks: {source}",
            )
        secret = await self.resolve_credential(source, "webhook_secret")
        try:
            result: WebhookResult = await src.handle_webhook(
                headers=headers, body=body, secret=secret
            )
        except NotImplementedError:
            return WebhookResult(
                accepted=False,
                triggered_sync=False,
                changed_item_ids=[],
                detail=f"source does not support webhooks: {source}",
            )
        return result

    # --- list_sources ----------------------------------------------------

    async def list_sources(self) -> list[SourceCard]:
        cards: list[SourceCard] = []
        for name, source in self._sources.items():
            status = await source.sync_status()
            identity = self._identity_for(name)
            unconfigured = isinstance(source, UnconfiguredSource)
            cards.append(
                SourceCard(
                    name=name,
                    identity=identity,
                    is_remote=source.is_remote,
                    items_total=status.items_cached,
                    assigned_to_me=0,  # populated by Task 8 read methods
                    last_sync_at=status.last_sync_at,
                    last_sync_age_secs=self._age_secs(status.last_sync_at),
                    health="amber" if unconfigured else self._health_light(status),
                    error=status.last_error,
                    unconfigured=unconfigured,
                )
            )
        return cards

    # --- sync_source / sync_all -----------------------------------------

    async def sync_source(self, name: str) -> SyncResult:
        if name not in self._sources:
            raise KeyError(f"unknown source: {name!r}")
        return await self._run_sync(name)

    async def source_status(self, name: str) -> SourceStatus:
        if name not in self._sources:
            raise KeyError(f"unknown source: {name!r}")
        return await self._sources[name].sync_status()

    async def source_health_check(self, name: str) -> HealthCheck:
        if name not in self._sources:
            raise KeyError(f"unknown source: {name!r}")
        return await self._sources[name].health_check()

    async def rebuild_source(self, name: str) -> None:
        """Rebuild one source in place: drain in-flight syncs, close old, swap new."""
        from notesmcp.aggregator.registry import build_sources
        from notesmcp.core.errors import ConfigError

        if name not in self._sources:
            raise ConfigError(f"unknown source: {name!r}")
        async with self._locks[name]:
            new = await build_sources(
                names=[name],
                cache=self._cache,
                settings=self._settings,
                credential_store=self._credential_store,
            )
            old = self._sources[name]
            await _safe_close(old)
            self._sources[name] = new[name]
            logger.info("rebuilt_source", extra={"source": name})

    async def find_assigned_to_me(self, *, source: str | None = None) -> list[Item]:
        rows = await self._cache.find_item_rows(source=source, assigned_to_me=True)
        return [_row_to_item(r) for r in rows]

    async def sync_all(self) -> dict[str, SyncResult]:
        targets = [
            n
            for n, s in self._sources.items()
            if s.is_remote and not isinstance(s, UnconfiguredSource)
        ]
        results = await asyncio.gather(
            *(self._run_sync(n) for n in targets), return_exceptions=False
        )
        return dict(zip(targets, results, strict=True))

    def stale_secs_for(self, name: str) -> int:
        """Configured staleness budget (`<source>_stale_secs`) for `name`, or 0."""
        return int(getattr(self._settings, f"{name}_stale_secs", 0) or 0)

    def is_stale_at(self, name: str, status: SourceStatus, *, now: datetime) -> bool:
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

    async def kick_stale_syncs(self) -> list[str]:
        """Schedule fire-and-forget syncs for every stale remote source.

        Called from on-access entry points (dashboard render, agent_context).
        Non-blocking: returns immediately with the names of sources actually
        scheduled. Throttled per source by `ON_ACCESS_KICK_THROTTLE_SECS`.
        Skips `local`, unconfigured stubs, and sources without credentials.
        """
        now = self._clock()
        scheduled: list[str] = []
        for name, source in list(self._sources.items()):
            if is_local(name):
                continue
            if not self.is_configured(name):
                continue
            if self.stale_secs_for(name) <= 0:
                continue
            last_kick = self._last_on_access_kick.get(name)
            if (
                last_kick is not None
                and (now - last_kick).total_seconds() < ON_ACCESS_KICK_THROTTLE_SECS
            ):
                continue
            # `_kick_pending` blocks a concurrent caller from racing past
            # sync_status while the first is still in flight, without
            # advancing the throttle for sources that turn out fresh or
            # error out — those cases must remain re-checkable immediately.
            if name in self._kick_pending:
                continue
            self._kick_pending.add(name)
            try:
                try:
                    status = await source.sync_status()
                except Exception:
                    logger.warning(
                        "on_access_sync_status_failed",
                        extra={"source": name, "trigger": "on_access"},
                    )
                    continue
                if not self.is_stale_at(name, status, now=now):
                    continue
                self._last_on_access_kick[name] = now
                task = asyncio.create_task(self._on_access_sync(name))
                self._on_access_tasks.add(task)
                task.add_done_callback(self._on_access_tasks.discard)
                scheduled.append(name)
                logger.info(
                    "on_access_sync_scheduled",
                    extra={"source": name, "trigger": "on_access"},
                )
            finally:
                self._kick_pending.discard(name)
        return scheduled

    async def _on_access_sync(self, name: str) -> None:
        """Run `sync_source` for an on-access kick, swallowing failures."""
        try:
            await self.sync_source(name)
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

    async def _run_sync(self, name: str) -> SyncResult:
        source = self._sources[name]
        if isinstance(source, UnconfiguredSource):
            logger.debug("source_skipped_unconfigured", extra={"source": name})
            return SyncResult(
                items_upserted=0,
                items_deleted=0,
                duration_ms=0,
                outcome="ok",
            )
        floor = int(getattr(self._settings, f"{name}_ratelimit_floor", 0) or 0)
        if floor > 0:
            status = await source.sync_status()
            remaining = status.ratelimit_remaining
            if remaining is not None and remaining < floor:
                raise RateLimitFloorReached(source=name, remaining=remaining, floor=floor)
        async with self._locks[name]:
            t0 = datetime.now(UTC)
            # Use "source" rather than "name" — "name" collides with the
            # built-in LogRecord.name attribute and logging will reject it.
            logger.info("source_sync_start", extra={"source": name})
            prior_assigned = await self._assigned_external_ids(name)
            try:
                result = await source.sync(since=None, identity=self._identity_for(name) or None)
            except Exception as exc:
                duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
                # logger.exception captures the traceback; surfaces programming bugs
                # while the catch still prevents asyncio.gather cascade-cancel in sync_all.
                logger.exception(
                    "source_sync_failed",
                    extra={"source": name, "duration_ms": duration_ms},
                )
                return SyncResult(
                    items_upserted=0,
                    items_deleted=0,
                    duration_ms=duration_ms,
                    outcome="failed",
                    error=type(exc).__name__,
                )
            logger.info(
                "source_sync_finish",
                extra={
                    "source": name,
                    "duration_ms": result.duration_ms,
                    "items_upserted": result.items_upserted,
                    "outcome": result.outcome,
                },
            )
            if result.outcome == "ok":
                await self._emit_assigned_delta(name, prior_assigned)
            return result

    async def _assigned_external_ids(self, name: str) -> set[str]:
        """Snapshot the set of `external_id`s currently flagged assigned-to-me.

        Includes archived and snoozed rows so a transition back into one of
        those buckets after a webhook still counts as "still assigned" rather
        than a phantom delta.
        """
        rows = await self._cache.find_item_rows(
            source=name,
            assigned_to_me=True,
            include_archived=True,
            include_snoozed=True,
            limit=10_000,
        )
        return {str(r["external_id"]) for r in rows if r.get("external_id")}

    async def _emit_assigned_delta(self, name: str, prior: set[str]) -> None:
        """Diff assigned IDs against `prior`; publish if anything new appeared."""
        current = await self._assigned_external_ids(name)
        added = sorted(current - prior)
        if not added:
            return
        await self.publish_event(
            {
                "type": "assigned_delta",
                "source": name,
                "added": added,
            }
        )

    # --- helpers --------------------------------------------------------

    def _identity_for(self, name: str) -> str:
        source = self._sources.get(name)
        if source is None:
            return ""
        return source.identity

    def _age_secs(self, last: datetime | None) -> int | None:
        if last is None:
            return None
        return int((datetime.now(UTC) - last).total_seconds())

    def _health_light(self, status: SourceStatus) -> HealthLight:
        if status.last_error:
            return "red"
        if status.last_sync_at is None:
            return "grey"
        return "green"

    # --- read / write -------------------------------------------------------

    async def find_items(
        self, query: ItemQuery | None = None, *, source: str | None = None
    ) -> list[Item]:
        q = query or ItemQuery()
        rows = await self._cache.find_item_rows(
            source=source,
            is_task=q.is_task,
            done=q.done,
            due_before=q.due_before,
            due_after=q.due_after,
            include_snoozed=q.include_snoozed,
            include_archived=q.include_archived,
            project_id=q.project_id,
            tag_ids=frozenset(q.tag_ids) if q.tag_ids else None,
            ready_only=q.ready_only,
            order_by=q.order_by,
            order=q.order,
            limit=q.limit,
            offset=q.offset,
        )
        return [_row_to_item(r) for r in rows]

    async def today(self, *, source: str | None = None) -> TodayBuckets:
        now = self._clock()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        tomorrow = start + timedelta(days=1)
        yesterday = start - timedelta(days=1)
        overdue = await self.find_items(
            ItemQuery(is_task=True, done=False, due_before=start, order_by="due", order="asc"),
            source=source,
        )
        due_today = await self.find_items(
            ItemQuery(
                is_task=True,
                done=False,
                due_after=start,
                due_before=tomorrow,
                order_by="due",
                order="asc",
            ),
            source=source,
        )
        snoozed_all = await self.find_items(ItemQuery(include_snoozed=True), source=source)
        snoozed_waking_today = [
            i
            for i in snoozed_all
            if i.snoozed_until is not None and start <= i.snoozed_until < tomorrow
        ]
        recent_done = await self.find_items(ItemQuery(is_task=True, done=True), source=source)
        recently_done = [i for i in recent_done if i.done_at is not None and i.done_at >= yesterday]
        return TodayBuckets(
            overdue=tuple(overdue),
            due_today=tuple(due_today),
            snoozed_waking_today=tuple(snoozed_waking_today),
            recently_done=tuple(recently_done),
        )

    async def inbox(self, *, source: str | None = None) -> list[Item]:
        items = await self.find_items(ItemQuery(limit=10_000), source=source)
        return [i for i in items if i.project_id is None]

    async def agent_context(self) -> AgentContext:
        """Compose a single LLM-friendly briefing across all sources.

        Dedup priority order: overdue > due_today > assigned_to_me > inbox > stale.
        An item that satisfies multiple buckets appears only in the highest-priority one.
        Returns partial=True if any sub-query failed; the affected bucket is empty.
        """
        # On-access freshness trigger — non-blocking. The briefing reflects
        # whatever is currently cached; freshly-scheduled syncs land on the
        # next call. Failures here must not crash the briefing.
        try:
            await self.kick_stale_syncs()
        except Exception:
            logger.warning("agent_context_kick_failed", exc_info=True)
        sub_labels = ("today", "inbox", "assigned_to_me", "stale_open_tasks", "list_sources")
        raw = await asyncio.gather(
            self.today(),
            self.inbox(),
            self.find_assigned_to_me(source=None),
            self.stale_open_tasks(min_age_days=AGENT_CONTEXT_STALE_MIN_AGE_DAYS),
            self.list_sources(),
            return_exceptions=True,
        )
        partial = False
        for label, result in zip(sub_labels, raw, strict=True):
            if isinstance(result, BaseException):
                partial = True
                logger.warning(
                    "agent_context_subcall_failed",
                    extra={"sub_call": label, "exc_class": type(result).__name__},
                )

        today_buckets = (
            raw[0]
            if not isinstance(raw[0], BaseException)
            else TodayBuckets(overdue=(), due_today=(), snoozed_waking_today=(), recently_done=())
        )
        inbox_items: list[Item] = [] if isinstance(raw[1], BaseException) else raw[1]
        assigned_items: list[Item] = [] if isinstance(raw[2], BaseException) else raw[2]
        stale_items: list[Item] = [] if isinstance(raw[3], BaseException) else raw[3]
        source_cards: list[SourceCard] = [] if isinstance(raw[4], BaseException) else raw[4]

        seen: set[ItemId] = set()

        def take(items: Iterable[Item], cap: int) -> tuple[Item, ...]:
            picked: list[Item] = []
            for it in items:
                if it.id in seen:
                    continue
                seen.add(it.id)
                picked.append(it)
                if len(picked) >= cap:
                    break
            return tuple(picked)

        # Cap by oldest-due-first for time-sensitive buckets so the most-overdue
        # / earliest-due items survive cap pressure rather than being dropped.
        far_future = datetime.max.replace(tzinfo=UTC)

        def by_due_asc(items: Iterable[Item]) -> list[Item]:
            return sorted(items, key=lambda i: i.due_at if i.due_at is not None else far_future)

        def newest_first(items: Iterable[Item]) -> list[Item]:
            return sorted(items, key=lambda i: i.updated_at, reverse=True)

        overdue = take(by_due_asc(today_buckets.overdue), AGENT_CONTEXT_PRIMARY_CAP)
        due_today = take(by_due_asc(today_buckets.due_today), AGENT_CONTEXT_PRIMARY_CAP)
        assigned_to_me = take(newest_first(assigned_items), AGENT_CONTEXT_PRIMARY_CAP)
        # inbox and stale: preserve the order returned by the underlying call.
        inbox_dedup = take(inbox_items, AGENT_CONTEXT_INBOX_CAP)
        stale = take(stale_items, AGENT_CONTEXT_STALE_CAP)

        # Reference lists — overlap with the above by design.
        recently_done = tuple(
            newest_first(today_buckets.recently_done)[:AGENT_CONTEXT_RECENTLY_DONE_CAP]
        )
        snoozed_waking_today = tuple(today_buckets.snoozed_waking_today)

        sources_healthy = sum(1 for c in source_cards if c.health == "green")
        sources_amber = sum(1 for c in source_cards if c.health == "amber")
        sources_red = sum(1 for c in source_cards if c.health == "red")
        sources_grey = sum(1 for c in source_cards if c.health == "grey")

        counts = AgentContextCounts(
            overdue=len(overdue),
            due_today=len(due_today),
            inbox=len(inbox_dedup),
            assigned_to_me=len(assigned_to_me),
            stale=len(stale),
            sources_healthy=sources_healthy,
            sources_amber=sources_amber,
            sources_red=sources_red,
            sources_grey=sources_grey,
        )

        return AgentContext(
            generated_at=datetime.now(UTC).isoformat(),
            overdue=overdue,
            due_today=due_today,
            snoozed_waking_today=snoozed_waking_today,
            recently_done=recently_done,
            inbox=inbox_dedup,
            assigned_to_me=assigned_to_me,
            stale=stale,
            sources=tuple(source_cards),
            counts=counts,
            partial=partial,
        )

    async def ready_to_work(self, limit: int = 50, *, source: str | None = None) -> list[Item]:
        return await self.find_items(
            ItemQuery(is_task=True, done=False, ready_only=True, limit=limit),
            source=source,
        )

    async def stale_open_tasks(
        self, min_age_days: int, limit: int = 50, *, source: str | None = None
    ) -> list[Item]:
        if min_age_days < 1:
            raise ValidationError(field="min_age_days", reason="must be >= 1")
        if limit < 1:
            raise ValidationError(field="limit", reason="must be >= 1")
        cutoff = self._clock() - timedelta(days=min_age_days)
        rows = await self.find_items(
            ItemQuery(
                is_task=True,
                done=False,
                order_by="updated",
                order="asc",
                limit=limit * 5,
            ),
            source=source,
        )
        return [it for it in rows if it.updated_at < cutoff][:limit]

    async def recent_activity(
        self, limit: int = 10, *, source: str | None = None
    ) -> list[ActivityEvent]:
        rows = await self.find_items(
            ItemQuery(
                order_by="updated",
                order="desc",
                limit=max(limit * 3, 30),
                include_archived=True,
                include_snoozed=True,
            ),
            source=source,
        )
        events: list[ActivityEvent] = []
        for it in rows:
            kind, when = classify_activity(it)
            events.append(ActivityEvent(kind=kind, item_id=it.id, title=it.title, occurred_at=when))
        events.sort(key=lambda e: e.occurred_at, reverse=True)
        return events[:limit]

    # --- bulk operations ------------------------------------------------

    async def bulk_snooze(
        self, *, query: ItemQuery, until: datetime, source: str | None = None
    ) -> BulkResult:
        """Snooze every item matching `query` until `until`. Skips read-only items per-item.

        Per-item, not all-or-nothing: a non-ReadOnlyError on item N propagates after
        items 0..N-1 have already been mutated.
        """

        async def op(item_id: ItemId) -> None:
            await self.snooze(item_id, until)

        return await self._run_bulk(query, op, source=source)

    async def bulk_archive(self, *, query: ItemQuery, source: str | None = None) -> BulkResult:
        """Archive every item matching `query`. Skips read-only items per-item.

        Per-item, not all-or-nothing: a non-ReadOnlyError on item N propagates after
        items 0..N-1 have already been mutated.
        """

        async def op(item_id: ItemId) -> None:
            await self.archive_item(item_id)

        return await self._run_bulk(query, op, source=source)

    async def bulk_tag(
        self,
        *,
        query: ItemQuery,
        add: tuple[str, ...] = (),
        remove: tuple[str, ...] = (),
        source: str | None = None,
    ) -> BulkResult:
        """Apply tag mutations to every item matching `query`. Skips read-only items per-item.

        At least one of `add` / `remove` must be non-empty. Per-item, not all-or-nothing.
        """
        if not add and not remove:
            raise ValidationError(field="tags", reason="must specify add or remove")

        async def op(item_id: ItemId) -> None:
            if add:
                await self.add_tags(item_id, add)
            if remove:
                await self.remove_tags(item_id, remove)

        return await self._run_bulk(query, op, source=source)

    async def _run_bulk(
        self,
        query: ItemQuery,
        op: Callable[[ItemId], Awaitable[None]],
        *,
        source: str | None = None,
    ) -> BulkResult:
        t0 = self._clock()
        # Override the caller's limit: the default `ItemQuery.limit=100` would
        # otherwise silently truncate matches and the bulk op would report
        # success on a partial set. MAX_BULK_LIMIT+1 lets the guard below fire
        # exactly when the user really has more than MAX_BULK_LIMIT matches.
        bulk_query = replace(query, limit=MAX_BULK_LIMIT + 1)
        matches = await self.find_items(bulk_query, source=source)
        if len(matches) > MAX_BULK_LIMIT:
            raise ValidationError(
                field="query",
                reason=f"bulk operation exceeds limit ({MAX_BULK_LIMIT}); narrow your filter",
            )
        # Bounded parallelism: remote-backed items each cost a network
        # round-trip; running them strictly sequentially made a 500-item bulk
        # ~500x RTT. A small semaphore keeps provider rate limits and the
        # per-source write locks happy while collapsing wall time. Results
        # are collected per-item and folded in match order so the skip
        # report stays deterministic.
        semaphore = asyncio.Semaphore(BULK_CONCURRENCY)

        async def _one(item_id: ItemId) -> BaseException | None:
            async with semaphore:
                try:
                    await op(item_id)
                except ReadOnlyError as e:
                    return e
                except Exception as e:
                    # Collect, don't cancel siblings mid-remote-write.
                    return e
                return None

        # return_exceptions=True so one item's transient failure (network
        # timeout, AdapterError, ValidationError) doesn't cancel up to
        # BULK_CONCURRENCY-1 sibling coroutines mid-remote-write, which
        # would leave the local cache diverged from the provider.
        outcomes = await asyncio.gather(
            *(_one(item.id) for item in matches), return_exceptions=True
        )
        applied = 0
        skipped = 0
        skipped_items: list[BulkSkip] = []
        for item, err in zip(matches, outcomes, strict=True):
            if err is None:
                applied += 1
                continue
            skipped += 1
            if len(skipped_items) < BULK_SKIPPED_REPORT_CAP:
                reason = "read_only" if isinstance(err, ReadOnlyError) else type(err).__name__
                src = err.source if isinstance(err, ReadOnlyError) else item.source
                skipped_items.append(
                    BulkSkip(item_id=str(item.id), source=src, reason=reason)
                )
        duration_ms = int((self._clock() - t0).total_seconds() * 1000)
        return BulkResult(
            matched=len(matches),
            applied=applied,
            skipped=skipped,
            skipped_items=tuple(skipped_items),
            duration_ms=duration_ms,
        )

    async def list_projects(
        self, *, include_archived: bool = False, source: str | None = None
    ) -> list[Project]:
        rows = await self._cache.list_project_rows(source=source)
        projects = [_row_to_project(r) for r in rows]
        if not include_archived:
            projects = [p for p in projects if not p.archived]
        return projects

    async def list_tags(self) -> list[Tag]:
        rows = await self._cache.list_tag_rows()
        return [_row_to_tag(r) for r in rows]

    async def update_item(
        self,
        item_id: ItemId | str,
        *,
        title: str | None = None,
        body: str | None = None,
        is_task: bool | None = None,
    ) -> Item:
        """Edit user-editable fields on a local item.

        F4 removed the ``*args, **kwargs`` signature and its dead
        ``**arbitrary_fields`` branch (an unvalidated write path into the
        items table with no live caller and no static coverage). The two
        real shapes — positional or keyword ``item_id`` — both bind against
        this signature; passing an unknown kwarg now fails at the call site
        the way any other typed method does.
        """
        iid = str(item_id)
        row = await self._cache.get_item_row(iid)
        if row is None:
            raise NotFoundError(f"item not found: {iid}")
        if not is_local(str(row["source"])):
            raise ReadOnlyError(source=str(row["source"]), item_id=iid)

        fields: dict[str, Any] = {"updated_at": self._clock().isoformat()}
        fields["title"] = row["title"] if title is None else validate_title(str(title))
        if body is not None:
            fields["body"] = body
        if is_task is not None:
            fields["is_task"] = is_task

        merged = {**row, **fields}
        await self._write_local_row(merged)
        updated = await self._cache.get_item_row(iid)
        if updated is None:
            # F13: post-write assert became an explicit AdapterError. The
            # row vanished between our write and the read-back — either a
            # concurrent DELETE or a torn cache; surface it at the origin.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {iid} vanished between update and read-back",
            )
        return _row_to_item(updated)

    async def _write_local_row(self, merged: dict[str, Any]) -> None:
        """Persist an existing local row using the merged dict."""
        await self._cache.upsert_item(
            id=str(merged["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
            external_url=(str(merged["external_url"]) if merged.get("external_url") else None),
            title=str(merged["title"]),
            body=str(merged["body"]) if merged.get("body") is not None else "",
            is_task=bool(merged.get("is_task", False)),
            done=bool(merged.get("done", False)),
            done_at=_iso_to_dt(merged.get("done_at")),
            due_at=_iso_to_dt(merged.get("due_at")),
            snoozed_until=_iso_to_dt(merged.get("snoozed_until")),
            project_id=(str(merged["project_id"]) if merged.get("project_id") else None),
            assigned_to_me=bool(merged.get("assigned_to_me", False)),
            archived=bool(merged.get("archived", False)),
            created_at=_iso_to_dt(merged.get("created_at")),
            updated_at=_iso_to_dt(merged.get("updated_at")),
            raw_payload=(str(merged["raw_payload"]) if merged.get("raw_payload") else None),
        )

    async def _write_cache_row(self, merged: dict[str, Any]) -> None:
        """Persist an existing row preserving its source / external_id.

        Used by the state-mutation paths (`mark_done`, `set_body`, etc.) after
        a remote write succeeds — the local cache mirrors the new value but the
        row keeps its remote provenance.
        """
        await self._cache.upsert_item(
            id=str(merged["id"]),
            source=str(merged["source"]),
            external_id=(str(merged["external_id"]) if merged.get("external_id") else None),
            external_url=(str(merged["external_url"]) if merged.get("external_url") else None),
            title=str(merged["title"]),
            body=str(merged["body"]) if merged.get("body") is not None else "",
            is_task=bool(merged.get("is_task", False)),
            done=bool(merged.get("done", False)),
            done_at=_iso_to_dt(merged.get("done_at")),
            due_at=_iso_to_dt(merged.get("due_at")),
            snoozed_until=_iso_to_dt(merged.get("snoozed_until")),
            project_id=(str(merged["project_id"]) if merged.get("project_id") else None),
            assigned_to_me=bool(merged.get("assigned_to_me", False)),
            archived=bool(merged.get("archived", False)),
            created_at=_iso_to_dt(merged.get("created_at")),
            updated_at=_iso_to_dt(merged.get("updated_at")),
            raw_payload=(str(merged["raw_payload"]) if merged.get("raw_payload") else None),
        )

    async def _require_item(self, item_id: str) -> dict[str, Any]:
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(f"item not found: {item_id}")
        return row

    async def _require_local(self, item_id: str) -> dict[str, Any]:
        row = await self._require_item(item_id)
        if not is_local(str(row["source"])):
            raise ReadOnlyError(source=str(row["source"]), item_id=item_id)
        return row

    async def _remote_write(self, row: dict[str, Any], op: str, **kwargs: Any) -> None:
        """Route a write to the source provider; surface NotConfigured / unsupported.

        - `NotConfiguredError` (stub source) propagates as-is so MCP / web map it
          to the existing `source_not_configured` error code.
        - `NotImplementedError` from the provider → ReadOnlyError (provider
          doesn't support this operation on this item type).
        - Missing remote provenance on the cache row (`external_id`) → AdapterError;
          providers raise the same for a missing `external_url`, so both
          cache-corruption symptoms surface uniformly.
        """
        source_name = str(row["source"])
        source = self._sources.get(source_name)
        if source is None:
            raise ReadOnlyError(source=source_name, item_id=str(row["id"]))
        method = getattr(source, op, None)
        if method is None:
            raise ReadOnlyError(source=source_name, item_id=str(row["id"]))
        external_id = row.get("external_id")
        if not external_id:
            raise AdapterError(
                backend=source_name,
                message=f"cannot resolve item: external_id missing on row {row['id']}",
            )
        external_url = str(row["external_url"]) if row.get("external_url") else None
        try:
            await method(external_id=str(external_id), external_url=external_url, **kwargs)
        except NotImplementedError as e:
            raise ReadOnlyError(source=source_name, item_id=str(row["id"])) from e

    async def _require_local_project(self, project_id: str) -> dict[str, Any]:
        row = await self._cache.get_project_row(project_id)
        if row is None:
            raise NotFoundError(f"project not found: {project_id}")
        if not is_local(str(row["source"])):
            raise ReadOnlyError(source=str(row["source"]), item_id=project_id)
        return row

    # --- item capture / state ------------------------------------------

    async def add_item(
        self,
        *,
        title: str | None = None,
        body: str | None = None,
        project_id: ProjectId | None = None,
        tags: Iterable[str] = (),
        is_task: bool = False,
        due_at: datetime | None = None,
        snoozed_until: datetime | None = None,
    ) -> Item:
        body = body or ""
        effective_title = validate_title(title or first_line(body))
        if project_id is not None:
            proj = await self._cache.get_project_row(str(project_id))
            if proj is None:
                raise NotFoundError(f"project not found: {project_id}")
        if snoozed_until is not None and snoozed_until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")

        tag_ids_list: list[TagId] = []
        for t in tags:
            tag = await self._get_or_create_tag(normalize_tag_name(t))
            tag_ids_list.append(tag.id)
        tag_ids = frozenset(tag_ids_list)

        now = self._clock()
        new_id = new_item_id()
        await self._cache.upsert_item(
            id=str(new_id),
            source=LOCAL_SOURCE,
            external_id=None,
            title=effective_title,
            body=body,
            is_task=is_task,
            done=False,
            done_at=None,
            due_at=due_at,
            snoozed_until=snoozed_until,
            project_id=str(project_id) if project_id is not None else None,
            assigned_to_me=False,
            archived=False,
            created_at=now,
            updated_at=now,
        )
        for tid in tag_ids:
            await self._cache.add_item_tag(item_id=str(new_id), tag_id=str(tid))
        row = await self._cache.get_item_row(str(new_id))
        if row is None:
            # F13: post-write invariant → AdapterError.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {new_id} vanished immediately after create",
            )
        item = _row_to_item(row)
        return _replace_tag_ids(item, tag_ids)

    async def _apply_mutation(
        self,
        item_id: ItemId,
        *,
        op: str,
        field_updates: dict[str, Any],
        remote_kwargs: dict[str, Any],
    ) -> Item:
        """Shared load -> merge -> branch -> reload -> enrich for state mutations.

        On a remote source the per-source lock is held across the remote write
        and the cache write so an in-flight sync cannot clobber the new row
        with stale upstream data.
        """
        row = await self._require_item(str(item_id))
        merged = {**row, **field_updates}
        if not is_local(str(row["source"])):
            async with self._locks[str(row["source"])]:
                await self._remote_write(row, op, **remote_kwargs)
                await self._write_cache_row(merged)
        else:
            await self._write_cache_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # F13: post-write invariant → explicit AdapterError so a torn
            # cache surfaces at its origin with the item id.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(_row_to_item(updated))

    async def set_body(self, item_id: ItemId, body: str) -> Item:
        now = self._clock()
        return await self._apply_mutation(
            item_id,
            op="set_body",
            field_updates={"body": body, "updated_at": now.isoformat()},
            remote_kwargs={"body": body},
        )

    async def archive_item(self, item_id: ItemId) -> None:
        row = await self._require_local(str(item_id))
        merged = {**row, "archived": True, "updated_at": self._clock().isoformat()}
        await self._write_local_row(merged)

    async def mark_done(self, item_id: ItemId, *, force: bool = False) -> Item:
        row = await self._require_item(str(item_id))
        if not bool(row["is_task"]):
            raise ValidationError(field="is_task", reason="item is a note, not a task")
        if not force:
            unresolved: list[ItemId] = []
            for bid in await self._cache.list_blockers(item_id=str(item_id)):
                blocker_row = await self._cache.get_item_row(bid)
                if blocker_row is not None and not bool(blocker_row["done"]):
                    unresolved.append(ItemId(bid))
            if unresolved:
                raise BlockedByDependenciesError(blocker_ids=tuple(unresolved))
        now = self._clock()
        return await self._apply_mutation(
            item_id,
            op="mark_done",
            field_updates={
                "done": True,
                "done_at": now.isoformat(),
                "updated_at": now.isoformat(),
            },
            remote_kwargs={},
        )

    async def mark_undone(self, item_id: ItemId) -> Item:
        now = self._clock()
        return await self._apply_mutation(
            item_id,
            op="mark_undone",
            field_updates={
                "done": False,
                "done_at": None,
                "updated_at": now.isoformat(),
            },
            remote_kwargs={},
        )

    async def snooze(self, item_id: ItemId, until: datetime) -> Item:
        if until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")
        row = await self._require_local(str(item_id))
        now = self._clock()
        merged = {
            **row,
            "snoozed_until": until.isoformat(),
            "updated_at": now.isoformat(),
        }
        await self._write_local_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # F13: post-write invariant → explicit AdapterError so a torn
            # cache surfaces at its origin with the item id.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(_row_to_item(updated))

    async def set_due(self, item_id: ItemId, due: datetime | None) -> Item:
        now = self._clock()
        return await self._apply_mutation(
            item_id,
            op="set_due",
            field_updates={
                "due_at": due.isoformat() if due else None,
                "updated_at": now.isoformat(),
            },
            remote_kwargs={"due_at": due},
        )

    # --- remote-only write-through (no local mirror) -------------------

    async def add_comment(self, item_id: ItemId, body: str) -> None:
        """Append a comment to the remote item. No local cache change.

        Comments are append-only on every supported remote and have no
        first-class representation in the unified cache, so this skips
        ``_apply_mutation`` and just calls ``_remote_write``.
        """
        row = await self._require_item(str(item_id))
        if is_local(str(row["source"])):
            raise ReadOnlyError(source=str(row["source"]), item_id=str(item_id))
        async with self._locks[str(row["source"])]:
            await self._remote_write(row, op="add_comment", body=body)

    async def set_assignee(self, item_id: ItemId, assignee: str | None) -> Item:
        """Set or clear the remote assignee. Local ``assigned_to_me`` is
        recomputed from the new value vs the source's known identity.

        Identity match delegates to the source via ``identity_matches`` so
        per-source canonicalisation (Azure UPN is case-insensitive, GitHub
        login is case-sensitive, etc.) stays consistent with whatever the
        sync path uses. Sources that don't define it fall back to plain
        case-sensitive equality.
        """
        row = await self._require_item(str(item_id))
        if is_local(str(row["source"])):
            raise ReadOnlyError(source=str(row["source"]), item_id=str(item_id))
        now = self._clock()
        source = self._sources.get(str(row["source"]))
        is_me = False
        if assignee and source is not None:
            matcher = getattr(source, "identity_matches", None)
            if callable(matcher):
                is_me = bool(matcher(assignee))
            else:
                my_identity = getattr(source, "identity", "")
                is_me = bool(my_identity) and assignee == my_identity
        return await self._apply_mutation(
            item_id,
            op="set_assignee",
            field_updates={
                "assigned_to_me": 1 if is_me else 0,
                "updated_at": now.isoformat(),
            },
            remote_kwargs={"assignee": assignee},
        )

    async def set_remote_status(self, item_id: ItemId, status: str) -> None:
        """Push a status string to the remote source's native state machine.

        Status semantics differ per source (github = state_reason, azure =
        System.State, notion = Status property option). The local cache row
        has no status column, so after the remote write returns we fire a
        non-blocking on-access sync for that source — that way the cache's
        derived ``done`` / ``open`` state catches up without the caller
        having to remember to ``sync_source`` separately.
        """
        row = await self._require_item(str(item_id))
        source_name = str(row["source"])
        if is_local(source_name):
            raise ReadOnlyError(source=source_name, item_id=str(item_id))
        async with self._locks[source_name]:
            await self._remote_write(row, op="set_remote_status", status=status)
        # Best-effort post-write sync. Errors here must not mask the success
        # of the remote write; _on_access_sync already swallows failures. We
        # piggy-back on the existing strong-ref set so the task isn't GC'd
        # mid-flight.
        task = asyncio.create_task(self._on_access_sync(source_name))
        self._on_access_tasks.add(task)
        task.add_done_callback(self._on_access_tasks.discard)

    async def add_remote_label(self, item_id: ItemId, label: str) -> Item:
        """Add a label to the remote item AND mirror as a local tag.

        Failure mode: if the remote write succeeds but the local tag mirror
        raises, the divergence is logged at ERROR with ``tag_mirror_drift``
        (full traceback via ``logger.exception``) and the original exception
        propagates. The next full source sync re-derives tags from the
        remote, healing the local state.
        """
        row = await self._require_item(str(item_id))
        source_name = str(row["source"])
        if is_local(source_name):
            raise ReadOnlyError(source=source_name, item_id=str(item_id))
        async with self._locks[source_name]:
            await self._remote_write(row, op="add_remote_label", label=label)
            try:
                tag = await self._get_or_create_tag(normalize_tag_name(label))
                await self._cache.add_item_tag(item_id=str(item_id), tag_id=str(tag.id))
            except Exception:
                logger.exception(
                    "tag_mirror_drift",
                    extra={
                        "op": "add_remote_label",
                        "source": source_name,
                        "item_id": str(item_id),
                        "label": label,
                        "hint": "remote write succeeded; cache mirror failed — next sync will heal",
                    },
                )
                raise
        refreshed = await self._cache.get_item_row(str(item_id))
        if refreshed is None:
            # F13: post-write invariant → explicit AdapterError.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between remote write and read-back",
            )
        return await self._enrich(_row_to_item(refreshed))

    async def remove_remote_label(self, item_id: ItemId, label: str) -> Item:
        """Remove a label from the remote item AND drop the matching local tag.

        Same divergence semantics as ``add_remote_label``.
        """
        row = await self._require_item(str(item_id))
        source_name = str(row["source"])
        if is_local(source_name):
            raise ReadOnlyError(source=source_name, item_id=str(item_id))
        async with self._locks[source_name]:
            await self._remote_write(row, op="remove_remote_label", label=label)
            try:
                existing = await self._cache.get_tag_by_name(normalize_tag_name(label))
                if existing is not None:
                    await self._cache.remove_item_tag(
                        item_id=str(item_id), tag_id=str(existing["id"])
                    )
            except Exception:
                logger.exception(
                    "tag_mirror_drift",
                    extra={
                        "op": "remove_remote_label",
                        "source": source_name,
                        "item_id": str(item_id),
                        "label": label,
                        "hint": "remote write succeeded; cache mirror failed — next sync will heal",
                    },
                )
                raise
        refreshed = await self._cache.get_item_row(str(item_id))
        if refreshed is None:
            # F13: post-write invariant → explicit AdapterError.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between remote write and read-back",
            )
        return await self._enrich(_row_to_item(refreshed))

    # --- organize -------------------------------------------------------

    async def set_project(self, item_id: ItemId, project_id: ProjectId | None) -> Item:
        row = await self._require_local(str(item_id))
        if project_id is not None:
            proj = await self._cache.get_project_row(str(project_id))
            if proj is None:
                raise NotFoundError(f"project not found: {project_id}")
        now = self._clock()
        merged = {
            **row,
            "project_id": str(project_id) if project_id is not None else None,
            "updated_at": now.isoformat(),
        }
        await self._write_local_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # F13: post-write invariant → explicit AdapterError so a torn
            # cache surfaces at its origin with the item id.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(_row_to_item(updated))

    async def add_tags(self, item_id: ItemId, names: Iterable[str]) -> Item:
        row = await self._require_local(str(item_id))
        for n in names:
            tag = await self._get_or_create_tag(normalize_tag_name(n))
            await self._cache.add_item_tag(item_id=str(item_id), tag_id=str(tag.id))
        now = self._clock()
        merged = {**row, "updated_at": now.isoformat()}
        await self._write_local_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # F13: post-write invariant → explicit AdapterError so a torn
            # cache surfaces at its origin with the item id.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(_row_to_item(updated))

    async def remove_tags(self, item_id: ItemId, names: Iterable[str]) -> Item:
        row = await self._require_local(str(item_id))
        for n in names:
            tag_row = await self._cache.get_tag_by_name(normalize_tag_name(n))
            if tag_row is None:
                continue
            await self._cache.remove_item_tag(item_id=str(item_id), tag_id=str(tag_row["id"]))
        now = self._clock()
        merged = {**row, "updated_at": now.isoformat()}
        await self._write_local_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # F13: post-write invariant → explicit AdapterError so a torn
            # cache surfaces at its origin with the item id.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(_row_to_item(updated))

    async def add_dependency(self, blocker_id: ItemId, blocked_id: ItemId) -> None:
        # Both items must exist; either being remote is fine for reads but
        # the edge itself is recorded locally and only meaningful for local
        # items. Match ItemService: existence-check both sides.
        if await self._cache.get_item_row(str(blocker_id)) is None:
            raise NotFoundError(f"item not found: {blocker_id}")
        if await self._cache.get_item_row(str(blocked_id)) is None:
            raise NotFoundError(f"item not found: {blocked_id}")
        await self._cache.add_dependency(blocker_id=str(blocker_id), blocked_id=str(blocked_id))

    async def remove_dependency(self, blocker_id: ItemId, blocked_id: ItemId) -> None:
        await self._cache.remove_dependency(blocker_id=str(blocker_id), blocked_id=str(blocked_id))

    # --- cross-source links --------------------------------------------

    async def link_items(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType | str = DEFAULT_LINK_TYPE,
    ) -> None:
        """Create a semantic link between two items in any source.

        Self-links raise ValidationError. Both items must exist. Idempotent.
        """
        if from_item_id == to_item_id:
            raise ValidationError(field="to_item_id", reason="cannot link an item to itself")
        kind = _coerce_link_type(link_type)
        if await self._cache.get_item_row(from_item_id) is None:
            raise NotFoundError(f"item not found: {from_item_id}")
        if await self._cache.get_item_row(to_item_id) is None:
            raise NotFoundError(f"item not found: {to_item_id}")
        await self._cache.add_link(
            from_item_id=from_item_id,
            to_item_id=to_item_id,
            link_type=kind,
            now=self._clock(),
        )

    async def unlink_items(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType | str,
    ) -> bool:
        """Remove a link. Returns True if a row was deleted, False otherwise."""
        kind = _coerce_link_type(link_type)
        return await self._cache.remove_link(
            from_item_id=from_item_id,
            to_item_id=to_item_id,
            link_type=kind,
        )

    async def list_links(self, item_id: str) -> dict[str, list[dict[str, Any]]]:
        """All links touching `item_id`, enriched with the other item's title and source."""
        outgoing_rows = await self._cache.list_links_from(item_id)
        incoming_rows = await self._cache.list_links_to(item_id)
        outgoing: list[dict[str, Any]] = []
        for row in outgoing_rows:
            other = await self._cache.get_item_row(row["to_item_id"])
            outgoing.append(
                {
                    "item_id": row["to_item_id"],
                    "link_type": row["link_type"],
                    "created_at": row["created_at"],
                    "item_title": other["title"] if other else None,
                    "item_source": other["source"] if other else None,
                }
            )
        incoming: list[dict[str, Any]] = []
        for row in incoming_rows:
            other = await self._cache.get_item_row(row["from_item_id"])
            incoming.append(
                {
                    "item_id": row["from_item_id"],
                    "link_type": row["link_type"],
                    "created_at": row["created_at"],
                    "item_title": other["title"] if other else None,
                    "item_source": other["source"] if other else None,
                }
            )
        return {"outgoing": outgoing, "incoming": incoming}

    # --- projects -------------------------------------------------------

    async def create_project(self, name: str, parent_id: ProjectId | None = None) -> Project:
        if not name.strip():
            raise ValidationError(field="name", reason="must not be empty")
        if parent_id is not None:
            parent = await self._cache.get_project_row(str(parent_id))
            if parent is None:
                raise NotFoundError(f"project not found: {parent_id}")
        now = self._clock()
        pid = new_project_id()
        await self._cache.upsert_project(
            id=str(pid),
            source=LOCAL_SOURCE,
            external_id=None,
            name=name.strip(),
            parent_id=str(parent_id) if parent_id is not None else None,
            archived=False,
            created_at=now,
            updated_at=now,
        )
        row = await self._cache.get_project_row(str(pid))
        if row is None:
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"project {pid} vanished immediately after create",
            )
        return _row_to_project(row)

    async def rename_project(self, project_id: ProjectId, name: str) -> Project:
        if not name.strip():
            raise ValidationError(field="name", reason="must not be empty")
        row = await self._require_local_project(str(project_id))
        now = self._clock()
        await self._cache.upsert_project(
            id=str(row["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
            name=name.strip(),
            parent_id=str(row["parent_id"]) if row["parent_id"] else None,
            archived=bool(row["archived"]),
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=now,
        )
        updated = await self._cache.get_project_row(str(project_id))
        if updated is None:
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"project {project_id} vanished between write and read-back",
            )
        return _row_to_project(updated)

    async def move_project(self, project_id: ProjectId, new_parent_id: ProjectId | None) -> Project:
        row = await self._require_local_project(str(project_id))
        if new_parent_id is not None:
            parent = await self._cache.get_project_row(str(new_parent_id))
            if parent is None:
                raise NotFoundError(f"project not found: {new_parent_id}")
        now = self._clock()
        await self._cache.upsert_project(
            id=str(row["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
            name=str(row["name"]),
            parent_id=str(new_parent_id) if new_parent_id is not None else None,
            archived=bool(row["archived"]),
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=now,
        )
        updated = await self._cache.get_project_row(str(project_id))
        if updated is None:
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"project {project_id} vanished between write and read-back",
            )
        return _row_to_project(updated)

    async def archive_project(self, project_id: ProjectId) -> None:
        row = await self._require_local_project(str(project_id))
        now = self._clock()
        await self._cache.upsert_project(
            id=str(row["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
            name=str(row["name"]),
            parent_id=str(row["parent_id"]) if row["parent_id"] else None,
            archived=True,
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=now,
        )

    async def get_project(self, project_id: ProjectId) -> Project:
        row = await self._cache.get_project_row(str(project_id))
        if row is None:
            raise NotFoundError(f"project not found: {project_id}")
        return _row_to_project(row)

    # --- read parity ----------------------------------------------------

    async def get_item(self, item_id: ItemId) -> ItemView:
        row = await self._cache.get_item_row(str(item_id))
        if row is None:
            raise NotFoundError(f"item not found: {item_id}")
        item = _row_to_item(row)
        project_name: str | None = None
        if item.project_id is not None:
            proj = await self._cache.get_project_row(str(item.project_id))
            project_name = proj["name"] if proj else None
        tag_id_list = await self._cache.get_item_tag_ids(str(item_id))
        all_tags = await self._cache.list_tag_rows()
        tags_by_id = {t["id"]: t["name"] for t in all_tags}
        tag_names = tuple(sorted(tags_by_id[tid] for tid in tag_id_list if tid in tags_by_id))
        blockers = tuple(ItemId(b) for b in await self._cache.list_blockers(item_id=str(item_id)))
        blocked_by = tuple(
            ItemId(b) for b in await self._cache.list_blocked_by(item_id=str(item_id))
        )
        item_with_tags = _replace_tag_ids(item, frozenset(TagId(t) for t in tag_id_list))
        return ItemView(
            item=item_with_tags,
            project_name=project_name,
            tag_names=tag_names,
            blockers=blockers,
            blocked_by=blocked_by,
        )

    async def search(self, text: str, limit: int = 50, *, source: str | None = None) -> list[Item]:
        rows = await self._cache.search_item_rows(text, limit=limit, source=source)
        return [_row_to_item(r) for r in rows]

    async def search_with_snippets(
        self, text: str, limit: int = 50, *, source: str | None = None
    ) -> list[SearchHit]:
        pairs = await self._cache.search_items_with_snippets(text, limit=limit, source=source)
        return [SearchHit(item=_row_to_item(r), snippet=snip) for r, snip in pairs]

    async def review(self, since: datetime) -> ReviewBuckets:
        all_items = await self.find_items(ItemQuery(limit=10_000))
        created = [i for i in all_items if i.created_at >= since]
        completed = [
            i for i in all_items if i.done and i.done_at is not None and i.done_at >= since
        ]
        still_open = [i for i in all_items if i.is_task and not i.done]
        stale = [i for i in still_open if i.updated_at < since]
        return ReviewBuckets(
            created=tuple(created),
            completed=tuple(completed),
            still_open=tuple(still_open),
            stale=tuple(stale),
        )

    async def backend_info(self) -> dict[str, Any]:
        names = sorted(self._sources.keys())
        if names == [LOCAL_SOURCE]:
            return {"backend": LOCAL_SOURCE, "identity": {}, "is_remote": False}
        if len(self._sources) == 1:
            name = names[0]
            return await self._sources[name].backend_info()
        identity = {n: self._identity_for(n) for n in names if self._identity_for(n)}
        # Only CONFIGURED remote sources count for is_remote — an aggregator
        # with local + 7 unconfigured providers is still effectively local, and
        # marking it remote makes the dashboard show a permanent "Stale · data
        # is old" chip with an active Sync Now button that has nothing to sync.
        # That reads to the user as a persistent sync failure.
        configured_remote = any(
            s.is_remote and not isinstance(s, UnconfiguredSource) for s in self._sources.values()
        )
        return {
            "backend": ",".join(names),
            "identity": identity,
            "is_remote": configured_remote,
        }

    async def sync(self) -> None:
        """Backwards-compat alias used by DashboardService — syncs all remote sources."""
        await self.sync_all()

    async def sync_status(self) -> dict[str, Any]:
        """Aggregated status across all sources for DashboardService."""
        remotes = [
            s
            for s in self._sources.values()
            if s.is_remote and not isinstance(s, UnconfiguredSource)
        ]
        if not remotes:
            return {"last_sync_at": None, "ratelimit_remaining": None}
        statuses = await asyncio.gather(*(s.sync_status() for s in remotes))
        last = max(
            (s.last_sync_at for s in statuses if s.last_sync_at is not None),
            default=None,
        )
        remaining = [s.ratelimit_remaining for s in statuses if s.ratelimit_remaining is not None]
        return {
            "last_sync_at": last.isoformat() if last else None,
            "ratelimit_remaining": min(remaining) if remaining else None,
        }

    # --- tag helpers ----------------------------------------------------

    async def _get_or_create_tag(self, name: str) -> Tag:
        existing = await self._cache.get_tag_by_name(name)
        if existing is not None:
            return _row_to_tag(existing)
        tid = new_tag_id()
        await self._cache.upsert_tag(id=str(tid), name=name)
        # The upsert may have collapsed onto an existing row with a different id.
        actual = await self._cache.get_tag_by_name(name)
        if actual is None:
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"tag {name!r} not visible after upsert",
            )
        return _row_to_tag(actual)

    async def _enrich(self, item: Item) -> Item:
        """Attach tag_ids from item_tags to the freshly-loaded item."""
        tag_id_list = await self._cache.get_item_tag_ids(str(item.id))
        return _replace_tag_ids(item, frozenset(TagId(t) for t in tag_id_list))


async def _safe_close(source: object) -> None:
    close = getattr(source, "close", None)
    if close is None:
        return
    try:
        await close()
    except Exception:
        logger.exception("error closing source during rebuild")


def _iso_to_dt(value: object) -> datetime | None:
    """Parse an ISO-8601 string back to datetime; None / empty pass through.

    Naive timestamps (legacy DBs that stored ``'2026-01-01'`` etc. without a
    zone) get treated as UTC so downstream arithmetic against a tz-aware
    ``datetime.now(UTC)`` does not raise. Real wall-clock skew is impossible
    to recover here — assuming UTC is the documented convention.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(value))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _row_to_item(row: dict[str, Any]) -> Item:
    """Map a raw cache row to a domain Item, preserving its `source` column."""
    return Item(
        id=ItemId(str(row["id"])),
        title=str(row["title"]),
        body=str(row["body"]) if row["body"] is not None else "",
        is_task=bool(row["is_task"]),
        done=bool(row["done"]),
        done_at=_iso_to_dt(row["done_at"]),
        due_at=_iso_to_dt(row["due_at"]),
        snoozed_until=_iso_to_dt(row["snoozed_until"]),
        project_id=ProjectId(str(row["project_id"])) if row["project_id"] else None,
        tag_ids=frozenset(),  # item_tags join deferred
        created_at=_iso_to_dt(row["created_at"]) or datetime.now(UTC),
        updated_at=_iso_to_dt(row["updated_at"]) or datetime.now(UTC),
        archived=bool(row["archived"]),
        source=str(row["source"]),
    )


def _row_to_project(row: dict[str, Any]) -> Project:
    """Map a raw cache row to a domain Project."""
    return Project(
        id=ProjectId(str(row["id"])),
        name=str(row["name"]),
        parent_id=ProjectId(str(row["parent_id"])) if row["parent_id"] else None,
        archived=bool(row["archived"]),
        created_at=_iso_to_dt(row["created_at"]) or datetime.now(UTC),
        updated_at=_iso_to_dt(row["updated_at"]) or datetime.now(UTC),
    )


def _row_to_tag(row: dict[str, Any]) -> Tag:
    """Map a raw cache row to a domain Tag."""
    return Tag(id=TagId(str(row["id"])), name=str(row["name"]))


def _replace_tag_ids(item: Item, tag_ids: frozenset[TagId]) -> Item:
    from dataclasses import replace

    return replace(item, tag_ids=tag_ids)


__all__ = [
    "AgentContext",
    "AgentContextCounts",
    "AggregatorService",
    "BulkResult",
    "BulkSkip",
]
