"""AggregatorService — the thing route layers hold a handle to.

Owns per-source asyncio.Lock for sync orchestration. Composes the events / sync
/ views / bulk / writes collaborators and delegates its public API to them so
the service class remains a thin dependency-wiring surface.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Iterable
from contextlib import AbstractContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._delegate import Delegate
from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.bulk import BulkCollaborator, BulkResult, BulkSkip
from notesmcp.aggregator.events import MAX_SSE_SUBSCRIBERS, EventBus
from notesmcp.aggregator.locks import LockRegistry
from notesmcp.aggregator.provider import (
    LOCAL_SOURCE,
    Comment,
    CommentReadableSource,
    HealthCheck,
    HealthLight,
    RemoteSearchableSource,
    SourceCard,
    SourceProvider,
    SourceStatus,
)
from notesmcp.aggregator.remote_search import RemoteSearchResult, remote_search
from notesmcp.aggregator.sync import SyncCollaborator
from notesmcp.aggregator.views import AgentContext, AgentContextCounts, ViewsCollaborator
from notesmcp.aggregator.writes import WritesCollaborator
from notesmcp.core.clock import Clock, LocalDay, load_zone, utc_now
from notesmcp.core.errors import NotConfiguredError, NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import (
    DEFAULT_LINK_TYPE,
    LinkType,
    is_local,
)
from notesmcp.security.scope import (
    current_actor,
    current_request_id,
    is_agent,
    require_scope,
)

if TYPE_CHECKING:
    from notesmcp.aggregator.background_sync import BackgroundSync
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)


class AggregatorService:
    def __init__(
        self,
        *,
        cache: UnifiedCache,
        sources: dict[str, SourceProvider],
        settings: Settings,
        credential_store: CredentialStore,
        clock: Clock = utc_now,
    ) -> None:
        self._cache = cache
        self._sources = sources
        self._settings = settings
        self._credential_store = credential_store
        self._clock = clock
        self._local_day = LocalDay(zone=load_zone(settings.timezone), clock=clock)
        self._locks = LockRegistry(sources)
        self._background_sync: BackgroundSync | None = None
        self._events = EventBus()
        cache.set_change_listener(self._events.publish_nowait)
        self._sync = SyncCollaborator(
            cache=cache,
            sources=self._sources,
            settings=settings,
            credential_store=credential_store,
            clock=clock,
            locks=self._locks,
            events=self._events,
            identity_for=self._identity_for,
            resolve_credential=self.resolve_credential,
        )
        self._writes = WritesCollaborator(
            cache=cache,
            sources=self._sources,
            clock=clock,
            zone=self._local_day.zone,
            locks=self._locks,
            sync=self._sync,
            idempotency_ttl=timedelta(days=settings.idempotency_ttl_days),
        )
        self._views = ViewsCollaborator(
            cache=cache,
            local_day=self._local_day,
            sync=self._sync,
            list_sources=self.list_sources,
        )
        self._bulk = BulkCollaborator(
            clock=clock,
            views=self._views,
            writes=self._writes,
            events=self._events,
        )

    @property
    def sources(self) -> dict[str, SourceProvider]:
        """Read-only view of registered sources for background workers."""
        return self._sources

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def local_day(self) -> LocalDay:
        """Calendar days in the configured time zone, on this service's clock."""
        return self._local_day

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
        """Return the registered source, or raise NotConfiguredError (400) if there is none."""
        if name not in self._sources:
            raise NotConfiguredError(name)
        return self._sources[name]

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

    def event_subscriber_count(self) -> int:
        """Current count of connected SSE event subscribers."""
        return self._events.subscriber_count()

    def close_streams(self) -> None:
        """End every open SSE stream (called when the server begins shutting down)."""
        self._events.close()

    def coalesce_item_changes(self) -> AbstractContextManager[None]:
        """Announce the item changes made inside the block as one live-update event."""
        return self._events.coalesce_item_changes()

    async def publish_event(self, event: dict[str, Any]) -> None:
        await self._events.publish(event)

    @asynccontextmanager
    async def subscribe_events(self) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        async with self._events.subscribe() as q:
            yield q

    # --- webhook dispatch ----------------------------------------------

    handle_webhook_for = Delegate("_sync", SyncCollaborator.handle_webhook_for)

    # --- source health / status ----------------------------------------

    async def list_sources(self, *, with_counts: bool = True) -> list[SourceCard]:
        """One card per source; ``with_counts=False`` skips the per-source assigned-to-me count."""
        cards: list[SourceCard] = []
        totals = await self._cache.count_items_by_source(include_archived=False)
        assigned = (
            await self._cache.count_items_by_source(
                assigned_to_me=True, done=False, include_archived=False
            )
            if with_counts
            else {}
        )
        for name, source in self._sources.items():
            status = await source.sync_status()
            identity = self._identity_for(name)
            unconfigured = isinstance(source, UnconfiguredSource)
            cards.append(
                SourceCard(
                    name=name,
                    identity=identity,
                    is_remote=source.is_remote,
                    # Counted from the shared cache, so a source that is not connected (no live
                    # provider status) still reports the items it synced before.
                    items_total=totals.get(name, 0),
                    assigned_to_me=assigned.get(name, 0),
                    last_sync_at=status.last_sync_at,
                    last_sync_age_secs=self._age_secs(status.last_sync_at),
                    health="amber" if unconfigured else self._health_light(status),
                    error=status.last_error,
                    unconfigured=unconfigured,
                    warnings=status.warnings,
                )
            )
        return cards

    async def source_status(self, name: str) -> SourceStatus:
        if name not in self._sources:
            raise KeyError(f"unknown source: {name!r}")
        return await self._sources[name].sync_status()

    async def source_health_check(self, name: str) -> HealthCheck:
        if name not in self._sources:
            raise KeyError(f"unknown source: {name!r}")
        return await self._sources[name].health_check()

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

    # --- sync delegates -------------------------------------------------

    sync_source = Delegate("_sync", SyncCollaborator.sync_source)

    sync_all = Delegate("_sync", SyncCollaborator.sync_all)

    restore_sync_states = Delegate("_sync", SyncCollaborator.restore_sync_states)

    async def rebuild_source(self, name: str) -> None:
        require_scope("admin")
        await self._sync.rebuild_source(name)

    def stale_secs_for(self, name: str) -> int:
        return self._sync.stale_secs_for(name)

    def is_stale_at(self, name: str, status: SourceStatus, *, now: datetime) -> bool:
        return self._sync.is_stale_at(name, status, now=now)

    kick_stale_syncs = Delegate("_sync", SyncCollaborator.kick_stale_syncs)

    # --- view delegates -------------------------------------------------

    find_items = Delegate("_views", ViewsCollaborator.find_items)

    find_assigned_to_me = Delegate("_views", ViewsCollaborator.find_assigned_to_me)

    today = Delegate("_views", ViewsCollaborator.today)

    inbox = Delegate("_views", ViewsCollaborator.inbox)

    ready_to_work = Delegate("_views", ViewsCollaborator.ready_to_work)

    stale_open_tasks = Delegate("_views", ViewsCollaborator.stale_open_tasks)

    recent_activity = Delegate("_views", ViewsCollaborator.recent_activity)

    agent_context = Delegate("_views", ViewsCollaborator.agent_context)

    get_item = Delegate("_views", ViewsCollaborator.get_item)

    list_projects = Delegate("_views", ViewsCollaborator.list_projects)

    list_tags = Delegate("_views", ViewsCollaborator.list_tags)

    search = Delegate("_views", ViewsCollaborator.search)

    search_with_snippets = Delegate("_views", ViewsCollaborator.search_with_snippets)

    review = Delegate("_views", ViewsCollaborator.review)

    # --- bulk delegates -------------------------------------------------

    bulk_snooze = Delegate("_bulk", BulkCollaborator.bulk_snooze)

    bulk_archive = Delegate("_bulk", BulkCollaborator.bulk_archive)

    bulk_complete = Delegate("_bulk", BulkCollaborator.bulk_complete)

    bulk_move = Delegate("_bulk", BulkCollaborator.bulk_move)

    bulk_set_due = Delegate("_bulk", BulkCollaborator.bulk_set_due)

    bulk_tag = Delegate("_bulk", BulkCollaborator.bulk_tag)

    # --- write delegates ------------------------------------------------

    add_item = Delegate("_writes", WritesCollaborator.add_item)

    update_item = Delegate("_writes", WritesCollaborator.update_item)

    duplicate_item = Delegate("_writes", WritesCollaborator.duplicate_item)

    set_body = Delegate("_writes", WritesCollaborator.set_body)
    wikilink_warnings = Delegate("_writes", WritesCollaborator.wikilink_warnings)

    async def archive_item(
        self, item_id: ItemId, *, expected_updated_at: datetime | None = None
    ) -> None:
        await self._writes.archive_item(item_id, expected_updated_at=expected_updated_at)

    manage_tag = Delegate("_writes", WritesCollaborator.manage_tag)
    create_tag = Delegate("_writes", WritesCollaborator.create_tag)

    async def revert_change(self, change_id: int) -> None:
        await self._writes.revert_change(change_id)

    async def accept_change(self, change_id: int) -> None:
        await self._writes.accept_change(change_id)

    async def restore_item(
        self, item_id: ItemId, *, expected_updated_at: datetime | None = None
    ) -> None:
        await self._writes.restore_item(item_id, expected_updated_at=expected_updated_at)

    find_item_by_external = Delegate("_views", ViewsCollaborator.find_item_by_external)

    item_history = Delegate("_views", ViewsCollaborator.item_history)

    summarize = Delegate("_views", ViewsCollaborator.summarize)

    async def comments(self, item_id: ItemId, *, limit: int = 50) -> list[Comment]:
        """The provider's comment thread for one item; local items have none."""
        row = await self._cache.get_item_row(str(item_id))
        if row is None:
            raise NotFoundError(f"item not found: {item_id}")
        source = str(row["source"])
        if is_local(source):
            return []
        provider = self._sources.get(source)
        if provider is None or isinstance(provider, UnconfiguredSource):
            raise NotConfiguredError(source)
        if not isinstance(provider, CommentReadableSource):
            raise ValidationError(field="source", reason=f"{source} does not support comments")
        found: list[Comment] = await provider.list_comments(
            external_id=str(row["external_id"]),
            external_url=str(row.get("external_url") or "") or None,
            limit=limit,
        )
        return found

    stats = Delegate("_views", ViewsCollaborator.stats)

    mark_done = Delegate("_writes", WritesCollaborator.mark_done)

    mark_undone = Delegate("_writes", WritesCollaborator.mark_undone)

    snooze = Delegate("_writes", WritesCollaborator.snooze)

    unsnooze = Delegate("_writes", WritesCollaborator.unsnooze)

    set_due = Delegate("_writes", WritesCollaborator.set_due)

    async def add_comment(
        self, item_id: ItemId, body: str, *, idempotency_key: str | None = None
    ) -> None:
        await self._writes.add_comment(item_id, body, idempotency_key=idempotency_key)

    set_assignee = Delegate("_writes", WritesCollaborator.set_assignee)

    async def set_remote_status(self, item_id: ItemId, status: str) -> None:
        await self._writes.set_remote_status(item_id, status)

    add_remote_label = Delegate("_writes", WritesCollaborator.add_remote_label)

    set_remote_repeat = Delegate("_writes", WritesCollaborator.set_remote_repeat)

    remove_remote_label = Delegate("_writes", WritesCollaborator.remove_remote_label)

    set_project = Delegate("_writes", WritesCollaborator.set_project)

    add_tags = Delegate("_writes", WritesCollaborator.add_tags)

    remove_tags = Delegate("_writes", WritesCollaborator.remove_tags)

    async def add_dependency(
        self,
        blocker_id: ItemId,
        blocked_id: ItemId,
        *,
        expected_updated_at: datetime | None = None,
    ) -> None:
        await self._writes.add_dependency(
            blocker_id, blocked_id, expected_updated_at=expected_updated_at
        )

    items_by_ids = Delegate("_views", ViewsCollaborator.items_by_ids)

    async def remote_search(
        self,
        text: str,
        *,
        limit: int = 10,
        timeout_secs: float = 2.5,
        only: Iterable[str] | None = None,
    ) -> RemoteSearchResult:
        """Search provider APIs live for matches that were never synced (see remote_search.py)."""
        return await remote_search(
            self._sources,
            self._cache,
            self._settings,
            text,
            limit=limit,
            timeout_secs=timeout_secs,
            only=only,
            clock=self._clock,
        )

    async def import_remote(self, source: str, external_id: str) -> str:
        """Store one provider item in the cache like a synced one; returns the local item id."""
        require_scope("write")
        provider = self._sources.get(source)
        if not isinstance(provider, RemoteSearchableSource):
            importable = sorted(
                name for name, p in self._sources.items() if isinstance(p, RemoteSearchableSource)
            )
            raise ValidationError(
                field="source",
                reason=(
                    f"{source!r} items cannot be imported one by one; import_remote takes a "
                    "`remote_hits` entry from search, from one of: "
                    f"{', '.join(importable) or 'none enabled'}"
                ),
            )
        item_id = await provider.import_remote(external_id)
        actor = current_actor()
        await self._cache.record_item_change(
            item_id=item_id,
            op="import_remote",
            actor_prefix=actor.prefix if actor else "system",
            actor_label=actor.label if actor else "system",
            request_id=current_request_id(),
            by_agent=is_agent(actor),
        )
        return item_id

    def has_remote_search(self) -> bool:
        return any(isinstance(s, RemoteSearchableSource) for s in self._sources.values())

    resolve_titles = Delegate("_views", ViewsCollaborator.resolve_titles)

    async def set_parent(self, item_id: ItemId, parent_id: ItemId | None) -> None:
        await self._writes.set_parent(item_id, parent_id)

    relationship_graph = Delegate("_views", ViewsCollaborator.relationship_graph)
    relationship_snapshot = Delegate("_views", ViewsCollaborator.relationship_snapshot)

    link_pairs = Delegate("_views", ViewsCollaborator.link_pairs)

    item_relationships = Delegate("_views", ViewsCollaborator.item_relationships)

    async def remove_dependency(
        self,
        blocker_id: ItemId,
        blocked_id: ItemId,
        *,
        expected_updated_at: datetime | None = None,
    ) -> None:
        await self._writes.remove_dependency(
            blocker_id, blocked_id, expected_updated_at=expected_updated_at
        )

    async def link_items(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType | str = DEFAULT_LINK_TYPE,
    ) -> None:
        await self._writes.link_items(
            from_item_id=from_item_id, to_item_id=to_item_id, link_type=link_type
        )

    unlink_items = Delegate("_writes", WritesCollaborator.unlink_items)

    list_links = Delegate("_writes", WritesCollaborator.list_links)

    create_project = Delegate("_writes", WritesCollaborator.create_project)

    rename_project = Delegate("_writes", WritesCollaborator.rename_project)

    move_project = Delegate("_writes", WritesCollaborator.move_project)

    async def archive_project(self, project_id: ProjectId) -> None:
        await self._writes.archive_project(project_id)

    unarchive_project = Delegate("_writes", WritesCollaborator.unarchive_project)

    get_project = Delegate("_writes", WritesCollaborator.get_project)

    check_parent = Delegate("_writes", WritesCollaborator.check_parent)

    # --- backwards-compat aggregate reads ------------------------------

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


async def _safe_close(source: object) -> None:
    close = getattr(source, "close", None)
    if close is None:
        return
    try:
        await close()
    except Exception:
        logger.exception("error closing source during rebuild")


__all__ = [
    "MAX_SSE_SUBSCRIBERS",
    "AgentContext",
    "AgentContextCounts",
    "AggregatorService",
    "BulkResult",
    "BulkSkip",
]
