"""AggregatorService — the thing route layers hold a handle to.

Owns per-source asyncio.Lock for sync orchestration. Composes the events / sync
/ views / bulk / writes collaborators and delegates its public API to them so
the service class remains a thin dependency-wiring surface.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextlib import AbstractContextManager, asynccontextmanager
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.agents import messaging
from notesmcp.aggregator._delegate import Delegate
from notesmcp.aggregator.archive_purge import purge_expired
from notesmcp.aggregator.bulk import BulkCollaborator, BulkItemResult, BulkResult
from notesmcp.aggregator.caller_cache import caller_cache
from notesmcp.aggregator.events import (
    AGENT_EVENT_TYPES,
    MAX_SSE_SUBSCRIBERS,
    RECORD_EVENT,
    EventBus,
    fenced_event,
)
from notesmcp.aggregator.hook_runner import HookRunner
from notesmcp.aggregator.locks import LockRegistry
from notesmcp.aggregator.outbound_webhooks import deliver_due
from notesmcp.aggregator.people import PeopleCollaborator
from notesmcp.aggregator.remote_reads import RemoteReads
from notesmcp.aggregator.scheduled_jobs import ScheduledJobs
from notesmcp.aggregator.sync import SHUTDOWN_DRAIN_SECS, SyncCollaborator
from notesmcp.aggregator.views import ViewsCollaborator
from notesmcp.aggregator.write_base import _provider_title
from notesmcp.aggregator.writes import WritesCollaborator
from notesmcp.core import limits
from notesmcp.core.clock import Clock, LocalDay, load_zone, utc_now
from notesmcp.core.errors import NotConfiguredError
from notesmcp.core.fence import Fence
from notesmcp.core.models import is_local
from notesmcp.core.updates import UpdateChannel
from notesmcp.hooks.contract import (
    HookContext,
    HookSpec,
    JobContext,
    JobSpec,
    Maintenance,
    SourceChanged,
)
from notesmcp.hooks.deliver_automations import JOB_NAME as DELIVER_AUTOMATIONS_JOB
from notesmcp.hooks.deliver_webhooks import JOB_NAME as DELIVER_WEBHOOKS_JOB
from notesmcp.hooks.discovery import discover_hooks, discover_jobs
from notesmcp.providers.contract import SourceProvider
from notesmcp.security.scope import (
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
        # One pass over the automations' agent runs at a time: each reads its limits, then starts.
        self.agent_runs_pass = asyncio.Lock()
        self._background_sync: BackgroundSync | None = None
        # Whether a write should wake webhook delivery: refreshed by each delivery run and set by
        # webhook_enabled. Stale False only waits for the minute's run; nothing is lost.
        self._webhooks_wanted = True
        # Automations work the same way; their delivery is plugged in by the bootstrap (it lives
        # in services, which build on the aggregator), so a bare service has none.
        self._automations_wanted = True
        self._automation_runner: Callable[[datetime], Awaitable[int]] | None = None
        # Set by a packaged build (desktop app or --serve); None when run from source.
        self.updates: UpdateChannel | None = None
        self._events = EventBus()
        cache.set_change_listener(self._item_changed)
        cache.agents.clock = clock
        self._hooks = HookRunner(
            [
                s
                for s in discover_hooks()
                if settings.hook_enabled(s.name, default=s.default_enabled)
            ],
            context=self._hook_context,
            coalesce=self._events.coalesce_item_changes,
        )
        self._people = PeopleCollaborator(cache=cache, sources=self._sources, clock=clock)
        self._sync = SyncCollaborator(
            cache=cache,
            sources=self._sources,
            settings=settings,
            credential_store=credential_store,
            clock=clock,
            locks=self._locks,
            events=self._events,
            hooks=self._hooks,
            people=self._people,
            after_changes=self.deliver_webhooks_soon,
        )
        self._writes = WritesCollaborator(
            cache=cache,
            sources=self._sources,
            clock=clock,
            zone=self._local_day.zone,
            locks=self._locks,
            sync=self._sync,
            people=self._people,
            idempotency_ttl=timedelta(days=settings.idempotency_ttl_days),
            body_hooks=self._hooks.run_inline,
        )
        self._views = ViewsCollaborator(
            cache=cache,
            local_day=self._local_day,
            sync=self._sync,
            source_names=lambda: self._sources.keys(),
        )
        self._remote = RemoteReads(
            cache=cache, sources=self._sources, settings=settings, clock=clock
        )
        self._bulk = BulkCollaborator(
            clock=clock,
            cache=cache,
            views=self._views,
            writes=self._writes,
            events=self._events,
        )
        self._jobs = ScheduledJobs(
            tuple(
                s
                for s in discover_jobs()
                if settings.hook_enabled(s.name, default=s.default_enabled)
            ),
            cache=cache,
            context=self._job_context,
        )

    def _hook_context(self, spec: HookSpec) -> HookContext:
        """What a sync hook may use: reads, live updates and wikilinks."""
        cache = self._cache
        return HookContext(
            name=spec.name,
            logger=logging.LoggerAdapter(logger, {"hook": spec.name}),
            publish=self._events.publish,
            get_items=cache.get_item_rows_by_ids,
            refresh_wikilinks=self._writes.refresh_wikilinks,
            source_title=_provider_title,
            sync_soon=self._sync_soon,
        )

    def _item_changed(self, event: dict[str, Any]) -> None:
        self._events.publish_nowait(event)
        self.deliver_webhooks_soon()

    def deliver_webhooks_soon(self) -> None:
        """Deliver webhooks and automations on a tick that starts now instead of within the
        minute, while one of each that is enabled can receive them (with none, a write wakes
        nothing)."""
        if self._background_sync is None:
            return
        if self._webhooks_wanted:
            self._background_sync.run_job_soon(DELIVER_WEBHOOKS_JOB)
        if self._automations_wanted and self._automation_runner is not None:
            self._background_sync.run_job_soon(DELIVER_AUTOMATIONS_JOB)

    def use_automation_runner(self, runner: Callable[[datetime], Awaitable[int]]) -> None:
        """Plug in automation delivery: queue what each enabled automation matched and send the
        due runs, answering how many were delivered."""
        self._automation_runner = runner

    def automations_changed(self) -> None:
        """An automation or channel was turned on: writes wake delivery again, starting now."""
        self._automations_wanted = True
        self.deliver_webhooks_soon()

    def webhook_enabled(self) -> None:
        """A webhook was created or turned back on: writes wake delivery again, starting now."""
        self._webhooks_wanted = True
        self.deliver_webhooks_soon()

    def _sync_soon(self, name: str) -> bool:
        # Local items need no sync; an unconfigured source has nothing to sync with.
        if self._background_sync is None or is_local(name) or not self._sync.is_configured(name):
            return False
        self._background_sync.sync_soon(name)
        return True

    def source_changed(self, name: str, *, connected: bool) -> None:
        """Tell the hooks a source was connected or disconnected; they run in the background."""
        self._hooks.dispatch(SourceChanged(name, connected, self._clock()))

    def _job_context(self, spec: JobSpec, now: datetime) -> JobContext:
        """What a scheduled job may use: housekeeping that keeps this server's retention."""
        cache, settings = self._cache, self._settings

        async def purge_archived(at: datetime) -> int:
            return await purge_expired(self, now=at)

        async def purge_idempotency_keys(at: datetime) -> int:
            return await cache.purge_idempotency_keys(
                before=at - timedelta(days=settings.idempotency_ttl_days)
            )

        async def prune_record_failures(at: datetime) -> None:
            cutoff = at - timedelta(days=settings.records_failure_retention_days)
            await cache.records.prune_record_failures(
                older_than=cutoff.isoformat(), keep=limits.MAX_RECORD_FAILURES
            )

        async def prune_change_logs(at: datetime) -> None:
            await cache.prune_change_log(at)
            await cache.records.prune_record_events(at)

        async def prune_agent_messages(at: datetime) -> int:
            return await messaging.prune_messages(cache, now=at)

        async def purge_oauth(at: datetime) -> int:
            ended = await cache.oauth.purge(at)
            for prefix in ended:
                logger.info("oauth_connection_expired", extra={"prefix": prefix})
            return len(ended)

        async def deliver_webhooks(at: datetime) -> int:
            delivered = await deliver_due(
                cache,
                self._credential_store,
                at,
                allow_private=settings.webhooks_allow_private,
                day=self._local_day,
            )
            # Read after the run: one turned off for failing stops waking delivery as well.
            self._webhooks_wanted = await cache.has_enabled_webhook()
            return delivered

        async def deliver_automations(at: datetime) -> int:
            if self._automation_runner is None:
                return 0
            delivered = await self._automation_runner(at)
            self._automations_wanted = await cache.automations.has_enabled_automation()
            return delivered

        async def check_updates(at: datetime) -> None:
            if self.updates is not None:
                await self.updates.tick(self._local_day.now())

        return JobContext(
            name=spec.name,
            logger=logging.LoggerAdapter(logger, {"job": spec.name}),
            now=now,
            maintenance=Maintenance(
                purge_archived=purge_archived,
                prune_change_log=prune_change_logs,
                purge_idempotency_keys=purge_idempotency_keys,
                prune_record_failures=prune_record_failures,
                prune_webhook_attempts=cache.prune_webhook_attempts,
                prune_automation_runs=cache.automations.prune_automation_runs,
                prune_agent_runs=cache.automation_agents.prune_agent_runs,
                prune_agent_messages=prune_agent_messages,
                purge_oauth=purge_oauth,
                refresh_planner_stats=cache.optimize_planner_stats,
            ),
            deliver_webhooks=deliver_webhooks,
            deliver_automations=deliver_automations,
            check_updates=check_updates,
        )

    def extension_failures(self) -> dict[str, dict[str, int]]:
        """How often each hook and scheduled job has failed since start, for ``/metrics``."""
        return {
            "hooks": dict(self._hooks.failures),
            "jobs": dict(self._jobs.failures + self._people.failures),
        }

    def follow_up_failures(self) -> int:
        """Completed repeating tasks whose next copy could not be made since start."""
        return self._writes.follow_up_failures

    async def run_due_jobs(
        self, now: datetime, *, wanted: frozenset[str] = frozenset(), only_wanted: bool = False
    ) -> list[str]:
        """Run the scheduled jobs due at ``now``, and ``wanted`` ones early (every tick);
        ``only_wanted`` runs just those, checking no other job (a wake that asked for one)."""
        return await self._jobs.run_due(now, wanted=wanted, only_wanted=only_wanted)

    def take_held_jobs(self) -> frozenset[str]:
        """The jobs a write asked for while they were running, free to run again now."""
        return self._jobs.take_held()

    async def drain_hooks(self) -> None:
        """Wait for the sync hooks started so far (tests, and before a clean shutdown)."""
        await self._hooks.drain()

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
        """The shared cache, narrowed to the current caller's projects when its key is fenced."""
        return caller_cache(self._cache)

    @property
    def credential_store(self) -> CredentialStore:
        """Credential store used to resolve and persist per-source secrets."""
        return self._credential_store

    def iter_sources(self) -> Iterable[tuple[str, SourceProvider]]:
        """Iterate (name, provider) pairs over every registered source."""
        return self._sources.items()

    def has_source(self, name: str) -> bool:
        return name in self._sources

    is_configured = Delegate("_sync", SyncCollaborator.is_configured)

    def get_source(self, name: str) -> SourceProvider | None:
        """Lookup a registered provider by name; None if unknown."""
        return self._sources.get(name)

    @property
    def clock(self) -> Clock:
        """The injectable clock every aggregator part reads the time from."""
        return self._clock

    def require_source(self, name: str) -> SourceProvider:
        """Return the enabled source, or raise NotConfiguredError (409) if it is not enabled."""
        if name not in self._sources:
            raise NotConfiguredError(name)
        return self._sources[name]

    async def close(self, *, drain_secs: float = SHUTDOWN_DRAIN_SECS) -> None:
        """Give running syncs ``drain_secs`` to finish, stop the rest, then close every source."""
        await self._sync.aclose(drain_secs=drain_secs)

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

    resolve_credential = Delegate("_sync", SyncCollaborator.resolve_credential)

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

    def announce_record_change(self, project_id: str, record_id: str | None = None) -> None:
        """Tell open record pages that a record (or, without ``record_id``, a type) changed."""
        event: dict[str, Any] = {"type": RECORD_EVENT, "project_id": project_id}
        if record_id is not None:
            event["record_id"] = record_id
        self._events.publish_nowait(event)
        self.deliver_webhooks_soon()

    async def event_for(
        self, event: dict[str, Any], fence: Fence | None, *, agent_events: bool
    ) -> dict[str, Any] | None:
        """``event`` as a subscriber with ``fence`` may see it (all of it without one), or None.

        ``agent_events`` is whether the subscriber may read agent chats; without it the events
        carrying agents' messages and answers are dropped.
        """
        if not agent_events and event.get("type") in AGENT_EVENT_TYPES:
            return None
        if fence is None:
            return event
        if event.get("type") == RECORD_EVENT:
            return event if fence.can_read(str(event.get("project_id"))) else None
        return await fenced_event(self._cache.get_fenced_copy(fence), event)

    def event_seq(self) -> int:
        """The ``seq`` of the newest live event; a new stream has seen everything up to it."""
        return self._events.seq

    def event_id(self, seq: int) -> str:
        """The SSE id of the live event numbered ``seq``."""
        return self._events.event_id(seq)

    @asynccontextmanager
    async def subscribe_events(
        self, *, last_event_id: str | None = None
    ) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        async with self._events.subscribe(last_event_id=last_event_id) as q:
            yield q

    # --- webhook dispatch ----------------------------------------------

    handle_webhook_for = Delegate("_sync", SyncCollaborator.handle_webhook_for)

    # --- source health / status ----------------------------------------

    list_sources = Delegate("_sync", SyncCollaborator.list_sources)
    source_status = Delegate("_sync", SyncCollaborator.source_status)
    source_health = Delegate("_sync", SyncCollaborator.source_health)
    source_health_check = Delegate("_sync", SyncCollaborator.source_health_check)

    # --- sync delegates -------------------------------------------------

    sync_source = Delegate("_sync", SyncCollaborator.sync_source)
    refresh_people = Delegate("_people", PeopleCollaborator.refresh_source)
    ensure_people_fresh = Delegate("_people", PeopleCollaborator.ensure_fresh)
    people_for_item = Delegate("_people", PeopleCollaborator.people_for_item)
    people_for_project = Delegate("_people", PeopleCollaborator.people_for_project)

    sync_all = Delegate("_sync", SyncCollaborator.sync_all)
    sync_all_targets = Delegate("_sync", SyncCollaborator.sync_all_targets)

    restore_sync_states = Delegate("_sync", SyncCollaborator.restore_sync_states)

    async def rebuild_source(self, name: str) -> None:
        require_scope("admin")
        await self._sync.rebuild_source(name)

    stale_secs_for = Delegate("_sync", SyncCollaborator.stale_secs_for)
    is_stale_at = Delegate("_sync", SyncCollaborator.is_stale_at)
    due_sources = Delegate("_sync", SyncCollaborator.due_sources)

    kick_stale_syncs = Delegate("_sync", SyncCollaborator.kick_stale_syncs)

    # --- view delegates -------------------------------------------------

    find_items = Delegate("_views", ViewsCollaborator.find_items)

    find_assigned_to_me = Delegate("_views", ViewsCollaborator.find_assigned_to_me)

    today = Delegate("_views", ViewsCollaborator.today)
    title_vocabulary = Delegate("_views", ViewsCollaborator.title_vocabulary)
    today_to_act_on = Delegate("_views", ViewsCollaborator.today_to_act_on)

    inbox = Delegate("_views", ViewsCollaborator.inbox)
    inbox_query = Delegate("_views", ViewsCollaborator.inbox_query)

    stale_open_tasks = Delegate("_views", ViewsCollaborator.stale_open_tasks)

    recent_activity = Delegate("_views", ViewsCollaborator.recent_activity)

    briefing_totals = Delegate("_views", ViewsCollaborator.briefing_totals)

    get_item = Delegate("_views", ViewsCollaborator.get_item)

    list_projects = Delegate("_views", ViewsCollaborator.list_projects)
    projects_by_ids = Delegate("_views", ViewsCollaborator.projects_by_ids)

    list_tags = Delegate("_views", ViewsCollaborator.list_tags)

    search = Delegate("_views", ViewsCollaborator.search)

    search_with_snippets = Delegate("_views", ViewsCollaborator.search_with_snippets)

    review = Delegate("_views", ViewsCollaborator.review)
    review_bucket = Delegate("_views", ViewsCollaborator.review_bucket)
    today_bucket = Delegate("_views", ViewsCollaborator.today_bucket)
    planned_today = Delegate("_views", ViewsCollaborator.planned_today)

    # --- bulk delegates -------------------------------------------------

    bulk_snooze = Delegate("_bulk", BulkCollaborator.bulk_snooze)

    bulk_wake = Delegate("_bulk", BulkCollaborator.bulk_wake)

    bulk_archive = Delegate("_bulk", BulkCollaborator.bulk_archive)

    bulk_restore = Delegate("_bulk", BulkCollaborator.bulk_restore)

    bulk_complete = Delegate("_bulk", BulkCollaborator.bulk_complete)

    bulk_reopen = Delegate("_bulk", BulkCollaborator.bulk_reopen)

    bulk_move = Delegate("_bulk", BulkCollaborator.bulk_move)

    bulk_set_due = Delegate("_bulk", BulkCollaborator.bulk_set_due)

    bulk_tag = Delegate("_bulk", BulkCollaborator.bulk_tag)

    bulk_assign = Delegate("_bulk", BulkCollaborator.bulk_assign)

    bulk_set_priority = Delegate("_bulk", BulkCollaborator.bulk_set_priority)

    bulk_plan = Delegate("_bulk", BulkCollaborator.bulk_plan)

    bulk_pin = Delegate("_bulk", BulkCollaborator.bulk_pin)

    # --- write delegates ------------------------------------------------

    add_item = Delegate("_writes", WritesCollaborator.add_item)

    update_item = Delegate("_writes", WritesCollaborator.update_item)

    duplicate_item = Delegate("_writes", WritesCollaborator.duplicate_item)
    run_once = Delegate("_writes", WritesCollaborator.run_once)
    run_once_at_least = Delegate("_writes", WritesCollaborator.run_once_at_least)

    set_body = Delegate("_writes", WritesCollaborator.set_body)
    title_warnings = Delegate("_writes", WritesCollaborator.title_warnings)
    wikilink_warnings = Delegate("_writes", WritesCollaborator.wikilink_warnings)

    archive_item = Delegate("_writes", WritesCollaborator.archive_item)

    rename_tag = Delegate("_writes", WritesCollaborator.rename_tag)
    update_tag = Delegate("_writes", WritesCollaborator.update_tag)

    merge_tags = Delegate("_writes", WritesCollaborator.merge_tags)

    delete_tag = Delegate("_writes", WritesCollaborator.delete_tag)
    create_tag = Delegate("_writes", WritesCollaborator.create_tag)

    revert_change = Delegate("_writes", WritesCollaborator.revert_change)
    restore_change = Delegate("_writes", WritesCollaborator.restore_change)

    accept_change = Delegate("_writes", WritesCollaborator.accept_change)

    restore_item = Delegate("_writes", WritesCollaborator.restore_item)

    find_item_by_external = Delegate("_views", ViewsCollaborator.find_item_by_external)

    summarize = Delegate("_views", ViewsCollaborator.summarize)

    comments = Delegate("_remote", RemoteReads.comments)

    stats = Delegate("_views", ViewsCollaborator.stats)

    mark_done = Delegate("_writes", WritesCollaborator.mark_done)

    mark_undone = Delegate("_writes", WritesCollaborator.mark_undone)

    snooze = Delegate("_writes", WritesCollaborator.snooze)

    unsnooze = Delegate("_writes", WritesCollaborator.unsnooze)

    set_due = Delegate("_writes", WritesCollaborator.set_due)

    add_comment = Delegate("_writes", WritesCollaborator.add_comment)

    set_assignee = Delegate("_writes", WritesCollaborator.set_assignee)

    check_provider_writes = Delegate("_writes", WritesCollaborator.check_provider_writes)

    set_remote_status = Delegate("_writes", WritesCollaborator.set_remote_status)

    add_remote_label = Delegate("_writes", WritesCollaborator.add_remote_label)

    set_remote_repeat = Delegate("_writes", WritesCollaborator.set_remote_repeat)

    remove_remote_label = Delegate("_writes", WritesCollaborator.remove_remote_label)

    set_project = Delegate("_writes", WritesCollaborator.set_project)

    add_tags = Delegate("_writes", WritesCollaborator.add_tags)

    remove_tags = Delegate("_writes", WritesCollaborator.remove_tags)

    pin_item = Delegate("_writes", WritesCollaborator.pin_item)

    unpin_item = Delegate("_writes", WritesCollaborator.unpin_item)

    set_priority = Delegate("_writes", WritesCollaborator.set_priority)

    set_plan = Delegate("_writes", WritesCollaborator.set_plan)

    set_repeat = Delegate("_writes", WritesCollaborator.set_repeat)

    add_dependency = Delegate("_writes", WritesCollaborator.add_dependency)

    items_by_ids = Delegate("_views", ViewsCollaborator.items_by_ids)

    remote_search = Delegate("_remote", RemoteReads.remote_search)
    has_remote_search = Delegate("_remote", RemoteReads.has_remote_search)
    import_remote = Delegate("_writes", WritesCollaborator.import_remote)

    resolve_wikilinks = Delegate("_views", ViewsCollaborator.resolve_wikilinks)
    resolve_titles = Delegate("_views", ViewsCollaborator.resolve_titles)

    set_parent = Delegate("_writes", WritesCollaborator.set_parent)

    relationship_graph = Delegate("_views", ViewsCollaborator.relationship_graph)
    relationship_snapshot = Delegate("_views", ViewsCollaborator.relationship_snapshot)

    link_pairs = Delegate("_views", ViewsCollaborator.link_pairs)

    item_relationships = Delegate("_views", ViewsCollaborator.item_relationships)

    remove_dependency = Delegate("_writes", WritesCollaborator.remove_dependency)

    link_items = Delegate("_writes", WritesCollaborator.link_items)

    unlink_items = Delegate("_writes", WritesCollaborator.unlink_items)

    list_links = Delegate("_writes", WritesCollaborator.list_links)

    create_project = Delegate("_writes", WritesCollaborator.create_project)

    update_project = Delegate("_writes", WritesCollaborator.update_project)

    archive_project = Delegate("_writes", WritesCollaborator.archive_project)

    unarchive_project = Delegate("_writes", WritesCollaborator.unarchive_project)

    get_project = Delegate("_writes", WritesCollaborator.get_project)

    check_parent = Delegate("_writes", WritesCollaborator.check_parent)


__all__ = [
    "MAX_SSE_SUBSCRIBERS",
    "AggregatorService",
    "BulkItemResult",
    "BulkResult",
]
