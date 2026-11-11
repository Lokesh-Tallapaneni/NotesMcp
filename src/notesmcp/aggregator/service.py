"""AggregatorService — the thing route layers hold a handle to.

Owns per-source asyncio.Lock for sync orchestration. Composes the events / sync
/ views / bulk / writes collaborators and delegates its public API to them so
the service class remains a thin dependency-wiring surface.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.bulk import BulkCollaborator, BulkResult, BulkSkip
from notesmcp.aggregator.events import MAX_SSE_SUBSCRIBERS, EventBus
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
    SyncResult,
    WebhookResult,
)
from notesmcp.aggregator.remote_search import RemoteSearchResult, remote_search
from notesmcp.aggregator.sync import Clock, SyncCollaborator
from notesmcp.aggregator.views import AgentContext, AgentContextCounts, ViewsCollaborator
from notesmcp.aggregator.writes import WritesCollaborator
from notesmcp.cache.unified import SearchFilters
from notesmcp.core.errors import AdapterError, NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import (
    DEFAULT_LINK_TYPE,
    Item,
    ItemQuery,
    LinkType,
    Project,
    Tag,
    is_local,
)
from notesmcp.core.relationships import Graph, ItemRelationships
from notesmcp.core.views import (
    ActivityEvent,
    ItemView,
    ReviewBuckets,
    SearchHit,
    TodayBuckets,
)
from notesmcp.security.scope import current_actor, current_request_id, require_scope

if TYPE_CHECKING:
    from notesmcp.aggregator.background_sync import BackgroundSync
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)


def _default_clock() -> datetime:
    return datetime.now(UTC)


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
        self._events = EventBus()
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
            locks=self._locks,
            sync=self._sync,
        )
        self._views = ViewsCollaborator(
            cache=cache,
            clock=clock,
            sync=self._sync,
            list_sources=self.list_sources,
        )
        self._bulk = BulkCollaborator(
            clock=clock,
            views=self._views,
            writes=self._writes,
        )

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

    async def publish_event(self, event: dict[str, Any]) -> None:
        await self._events.publish(event)

    @asynccontextmanager
    async def subscribe_events(self) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        async with self._events.subscribe() as q:
            yield q

    # --- webhook dispatch ----------------------------------------------

    async def handle_webhook_for(
        self, source: str, *, headers: Mapping[str, str], body: bytes
    ) -> WebhookResult:
        return await self._sync.handle_webhook_for(source, headers=headers, body=body)

    # --- source health / status ----------------------------------------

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
                    assigned_to_me=await self._cache.count_items(
                        source=name, assigned_to_me=True, done=False, include_archived=False
                    ),
                    last_sync_at=status.last_sync_at,
                    last_sync_age_secs=self._age_secs(status.last_sync_at),
                    health="amber" if unconfigured else self._health_light(status),
                    error=status.last_error,
                    unconfigured=unconfigured,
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

    async def sync_source(self, name: str) -> SyncResult:
        return await self._sync.sync_source(name)

    async def sync_all(self) -> dict[str, SyncResult]:
        return await self._sync.sync_all()

    async def rebuild_source(self, name: str) -> None:
        require_scope("admin")
        await self._sync.rebuild_source(name)

    def stale_secs_for(self, name: str) -> int:
        return self._sync.stale_secs_for(name)

    def is_stale_at(self, name: str, status: SourceStatus, *, now: datetime) -> bool:
        return self._sync.is_stale_at(name, status, now=now)

    async def kick_stale_syncs(self) -> list[str]:
        return await self._sync.kick_stale_syncs()

    # --- view delegates -------------------------------------------------

    async def find_items(
        self, query: ItemQuery | None = None, *, source: str | None = None
    ) -> list[Item]:
        return await self._views.find_items(query, source=source)

    async def find_assigned_to_me(self, *, source: str | None = None) -> list[Item]:
        return await self._views.find_assigned_to_me(source=source)

    async def today(self, *, source: str | None = None) -> TodayBuckets:
        return await self._views.today(source=source)

    async def inbox(self, *, limit: int = 500, source: str | None = None) -> list[Item]:
        return await self._views.inbox(limit=limit, source=source)

    async def ready_to_work(self, limit: int = 50, *, source: str | None = None) -> list[Item]:
        return await self._views.ready_to_work(limit, source=source)

    async def stale_open_tasks(
        self, min_age_days: int, limit: int = 50, *, source: str | None = None
    ) -> list[Item]:
        return await self._views.stale_open_tasks(min_age_days, limit, source=source)

    async def recent_activity(
        self, limit: int = 10, *, source: str | None = None
    ) -> list[ActivityEvent]:
        return await self._views.recent_activity(limit, source=source)

    async def agent_context(self) -> AgentContext:
        return await self._views.agent_context()

    async def get_item(self, item_id: ItemId) -> ItemView:
        return await self._views.get_item(item_id)

    async def list_projects(
        self, *, include_archived: bool = False, source: str | None = None
    ) -> list[Project]:
        return await self._views.list_projects(include_archived=include_archived, source=source)

    async def list_tags(self) -> list[Tag]:
        return await self._views.list_tags()

    async def search(
        self,
        text: str,
        limit: int = 50,
        *,
        offset: int = 0,
        source: str | None = None,
        filters: SearchFilters | None = None,
    ) -> list[Item]:
        return await self._views.search(text, limit, offset=offset, source=source, filters=filters)

    async def search_with_snippets(
        self,
        text: str,
        limit: int = 50,
        *,
        offset: int = 0,
        source: str | None = None,
        filters: SearchFilters | None = None,
    ) -> list[SearchHit]:
        return await self._views.search_with_snippets(
            text, limit, offset=offset, source=source, filters=filters
        )

    async def review(self, since: datetime) -> ReviewBuckets:
        return await self._views.review(since)

    # --- bulk delegates -------------------------------------------------

    async def bulk_snooze(
        self, *, query: ItemQuery, until: datetime, source: str | None = None
    ) -> BulkResult:
        return await self._bulk.bulk_snooze(query=query, until=until, source=source)

    async def bulk_archive(self, *, query: ItemQuery, source: str | None = None) -> BulkResult:
        return await self._bulk.bulk_archive(query=query, source=source)

    async def bulk_complete(
        self, *, query: ItemQuery, force: bool = False, source: str | None = None
    ) -> BulkResult:
        return await self._bulk.bulk_complete(query=query, force=force, source=source)

    async def bulk_move(
        self, *, query: ItemQuery, project_id: ProjectId | None, source: str | None = None
    ) -> BulkResult:
        return await self._bulk.bulk_move(query=query, project_id=project_id, source=source)

    async def bulk_set_due(
        self, *, query: ItemQuery, due: datetime | None, source: str | None = None
    ) -> BulkResult:
        return await self._bulk.bulk_set_due(query=query, due=due, source=source)

    async def bulk_tag(
        self,
        *,
        query: ItemQuery,
        add: tuple[str, ...] = (),
        remove: tuple[str, ...] = (),
        source: str | None = None,
    ) -> BulkResult:
        return await self._bulk.bulk_tag(query=query, add=add, remove=remove, source=source)

    # --- write delegates ------------------------------------------------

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
        idempotency_key: str | None = None,
    ) -> Item:
        return await self._writes.add_item(
            title=title,
            body=body,
            project_id=project_id,
            tags=tags,
            is_task=is_task,
            due_at=due_at,
            snoozed_until=snoozed_until,
            idempotency_key=idempotency_key,
        )

    async def update_item(
        self,
        item_id: ItemId | str,
        *,
        title: str | None = None,
        body: str | None = None,
        is_task: bool | None = None,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        return await self._writes.update_item(
            item_id,
            title=title,
            body=body,
            is_task=is_task,
            expected_updated_at=expected_updated_at,
        )

    async def duplicate_item(self, item_id: ItemId, *, title_suffix: str = " (copy)") -> Item:
        return await self._writes.duplicate_item(item_id, title_suffix=title_suffix)

    async def set_body(
        self, item_id: ItemId, body: str, *, expected_updated_at: datetime | None = None
    ) -> Item:
        return await self._writes.set_body(item_id, body, expected_updated_at=expected_updated_at)

    async def archive_item(self, item_id: ItemId) -> None:
        await self._writes.archive_item(item_id)

    async def manage_tag(
        self, action: str, name: str, new_name: str | None = None
    ) -> dict[str, Any]:
        return await self._writes.manage_tag(action, name, new_name)

    async def revert_change(self, change_id: int) -> None:
        await self._writes.revert_change(change_id)

    async def accept_change(self, change_id: int) -> None:
        await self._writes.accept_change(change_id)

    async def restore_item(self, item_id: ItemId) -> None:
        await self._writes.restore_item(item_id)

    async def find_item_by_external(self, source: str, external_id: str) -> Item | None:
        return await self._views.find_item_by_external(source, external_id)

    async def item_history(self, item_id: ItemId, *, limit: int = 50) -> list[dict[str, Any]]:
        return await self._views.item_history(item_id, limit=limit)

    async def summarize(
        self, dimensions: list[str], *, source: str | None = None, is_task: bool | None = None
    ) -> list[dict[str, Any]]:
        return await self._views.summarize(dimensions, source=source, is_task=is_task)

    async def comments(self, item_id: ItemId, *, limit: int = 50) -> list[Comment]:
        """The provider's comment thread for one item; local items have none."""
        row = await self._cache.get_item_row(str(item_id))
        if row is None:
            raise NotFoundError(f"item not found: {item_id}")
        source = str(row["source"])
        if is_local(source):
            return []
        provider = self._sources.get(source)
        if not isinstance(provider, CommentReadableSource):
            raise ValidationError(field="source", reason=f"{source} does not support comments")
        found: list[Comment] = await provider.list_comments(
            external_id=str(row["external_id"]),
            external_url=str(row.get("external_url") or "") or None,
            limit=limit,
        )
        return found

    async def stats(self, *, source: str | None = None, days: int = 14) -> dict[str, Any]:
        return await self._views.stats(source=source, days=days)

    async def mark_done(self, item_id: ItemId, *, force: bool = False) -> Item:
        return await self._writes.mark_done(item_id, force=force)

    async def mark_undone(self, item_id: ItemId) -> Item:
        return await self._writes.mark_undone(item_id)

    async def snooze(self, item_id: ItemId, until: datetime) -> Item:
        return await self._writes.snooze(item_id, until)

    async def unsnooze(self, item_id: ItemId) -> Item:
        return await self._writes.unsnooze(item_id)

    async def set_due(self, item_id: ItemId, due: datetime | None) -> Item:
        return await self._writes.set_due(item_id, due)

    async def add_comment(self, item_id: ItemId, body: str) -> None:
        await self._writes.add_comment(item_id, body)

    async def set_assignee(self, item_id: ItemId, assignee: str | None) -> Item:
        return await self._writes.set_assignee(item_id, assignee)

    async def set_remote_status(self, item_id: ItemId, status: str) -> None:
        await self._writes.set_remote_status(item_id, status)

    async def add_remote_label(self, item_id: ItemId, label: str) -> Item:
        return await self._writes.add_remote_label(item_id, label)

    async def remove_remote_label(self, item_id: ItemId, label: str) -> Item:
        return await self._writes.remove_remote_label(item_id, label)

    async def set_project(self, item_id: ItemId, project_id: ProjectId | None) -> Item:
        return await self._writes.set_project(item_id, project_id)

    async def add_tags(self, item_id: ItemId, names: Iterable[str]) -> Item:
        return await self._writes.add_tags(item_id, names)

    async def remove_tags(self, item_id: ItemId, names: Iterable[str]) -> Item:
        return await self._writes.remove_tags(item_id, names)

    async def add_dependency(self, blocker_id: ItemId, blocked_id: ItemId) -> None:
        await self._writes.add_dependency(blocker_id, blocked_id)

    async def items_by_ids(self, ids: list[str]) -> list[Item]:
        return await self._views.items_by_ids(ids)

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
        )

    async def import_remote(self, source: str, external_id: str) -> str:
        """Store one provider item in the cache like a synced one; returns the local item id."""
        require_scope("write")
        provider = self._sources.get(source)
        if not isinstance(provider, RemoteSearchableSource):
            raise ValidationError(field="source", reason=f"{source!r} cannot import single items")
        item_id = await provider.import_remote(external_id)
        await self._cache.record_item_change(
            item_id=item_id,
            op="import_remote",
            actor_prefix=(current_actor().prefix if current_actor() else "system"),
            actor_label=(current_actor().label if current_actor() else "system"),
            request_id=current_request_id(),
        )
        return item_id

    def has_remote_search(self) -> bool:
        return any(isinstance(s, RemoteSearchableSource) for s in self._sources.values())

    async def resolve_titles(self, titles: Iterable[str]) -> dict[str, list[str]]:
        return await self._views.resolve_titles(titles)

    async def set_parent(self, item_id: ItemId, parent_id: ItemId | None) -> None:
        await self._writes.set_parent(item_id, parent_id)

    async def relationship_graph(self) -> Graph:
        return await self._views.relationship_graph()

    async def link_pairs(self) -> list[tuple[str, str]]:
        return await self._views.link_pairs()

    async def item_relationships(self, item_id: ItemId) -> ItemRelationships:
        return await self._views.item_relationships(item_id)

    async def remove_dependency(self, blocker_id: ItemId, blocked_id: ItemId) -> None:
        await self._writes.remove_dependency(blocker_id, blocked_id)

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

    async def unlink_items(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType | str,
    ) -> bool:
        return await self._writes.unlink_items(
            from_item_id=from_item_id, to_item_id=to_item_id, link_type=link_type
        )

    async def list_links(self, item_id: str) -> dict[str, list[dict[str, Any]]]:
        return await self._writes.list_links(item_id)

    async def create_project(self, name: str, parent_id: ProjectId | None = None) -> Project:
        return await self._writes.create_project(name, parent_id)

    async def rename_project(self, project_id: ProjectId, name: str) -> Project:
        return await self._writes.rename_project(project_id, name)

    async def move_project(self, project_id: ProjectId, new_parent_id: ProjectId | None) -> Project:
        return await self._writes.move_project(project_id, new_parent_id)

    async def archive_project(self, project_id: ProjectId) -> None:
        await self._writes.archive_project(project_id)

    async def get_project(self, project_id: ProjectId) -> Project:
        return await self._writes.get_project(project_id)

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
