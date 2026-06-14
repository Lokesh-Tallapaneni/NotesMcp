"""Aggregator + value objects for the /dashboard view.

The service holds an asyncio.Lock used by the auto-sync trigger to prevent
two overlapping /dashboard reloads from each kicking off their own
adapter.sync(). The lock is the only mutable state on the service; the
DashboardView and its sub-dataclasses are immutable.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from notesmcp.aggregator.provider import SourceCard
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, ItemQuery, Tag
from notesmcp.core.views import ActivityKind

if TYPE_CHECKING:
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.config import Settings
    from notesmcp.core.services import ItemService

logger = logging.getLogger(__name__)


def format_relative_time(then: datetime, *, now: datetime | None = None) -> str:
    """Render `then` as 'just now' / '4m ago' / '2h ago' / '3d ago'."""
    now = now or datetime.now(UTC)
    delta = now - then
    if delta < timedelta(0):
        return "just now"  # future timestamps clamped — clock skew tolerance
    if delta < timedelta(seconds=45):
        return "just now"
    if delta < timedelta(hours=1):
        return f"{int(delta.total_seconds() // 60)}m ago"
    if delta < timedelta(days=1):
        return f"{int(delta.total_seconds() // 3600)}h ago"
    return f"{delta.days}d ago"


@dataclass(frozen=True, slots=True)
class BackendCard:
    backend: str
    identity_label: str
    is_remote: bool
    last_sync_at: datetime | None
    last_sync_age_label: str | None
    ratelimit_remaining: int | None
    syncing: bool
    is_stale: bool
    error: str | None


@dataclass(frozen=True, slots=True)
class KPIStrip:
    items: int
    open_tasks: int
    projects: int
    tags: int
    overdue: int


@dataclass(frozen=True, slots=True)
class ItemRow:
    id: ItemId
    title: str
    is_task: bool
    done: bool
    project_name: str | None
    tag_names: tuple[str, ...]
    due_label: str | None
    age_label: str | None
    source: str = "local"


@dataclass(frozen=True, slots=True)
class BacklogFocus:
    overdue: tuple[ItemRow, ...]
    due_today: tuple[ItemRow, ...]
    ready_to_work: tuple[ItemRow, ...]
    stale: tuple[ItemRow, ...]


@dataclass(frozen=True, slots=True)
class ActivityEventRow:
    kind: ActivityKind
    item_id: ItemId
    title: str
    occurred_at: datetime
    relative_label: str
    source: str = "local"


@dataclass(frozen=True, slots=True)
class ProjectRow:
    id: ProjectId
    name: str
    item_count: int
    open_count: int


@dataclass(frozen=True, slots=True)
class ProjectsBreakdown:
    rows: tuple[ProjectRow, ...]
    total_projects: int


@dataclass(frozen=True, slots=True)
class TagRow:
    name: str
    item_count: int


@dataclass(frozen=True, slots=True)
class TagsCloud:
    tags: tuple[TagRow, ...]
    total_tags: int


@dataclass(frozen=True, slots=True)
class DashboardView:
    backend: BackendCard
    kpis: KPIStrip
    backlog: BacklogFocus
    recent: tuple[ActivityEventRow, ...]
    projects: ProjectsBreakdown
    tags: TagsCloud
    is_empty: bool
    sources: tuple[SourceCard, ...] = ()
    active_source: str | None = None


@dataclass(frozen=True, slots=True)
class _ProjectCount:
    total: int
    open: int


class DashboardService:
    """Aggregator. Constructed once per Veloce app; injected via app.state."""

    def __init__(self, *, service: ItemService | AggregatorService, settings: Settings) -> None:
        self._svc = service
        self._settings = settings
        self._sync_lock = asyncio.Lock()
        # Strong references to background tasks; prevents GC before completion.
        self._bg_tasks: set[asyncio.Task[None]] = set()

    async def build_view(self, *, source_filter: str | None = None) -> DashboardView:
        from notesmcp.aggregator.service import AggregatorService

        now = datetime.now(UTC)

        backend_card = await self._build_backend_card(now)
        await self._maybe_schedule_sync(backend_card)

        agg: AggregatorService | None = (
            self._svc if isinstance(self._svc, AggregatorService) else None
        )
        sources: tuple[SourceCard, ...] = ()
        if agg is not None:
            sources = tuple(await agg.list_sources())

        sf: str | None = source_filter if agg is not None else None

        stale_days = self._settings.dashboard_stale_task_days
        if agg is not None:
            all_items_task = asyncio.create_task(
                agg.find_items(ItemQuery(limit=10_000, include_snoozed=True), source=sf)
            )
            projects_task = asyncio.create_task(agg.list_projects(source=sf))
            today_task = asyncio.create_task(agg.today(source=sf))
            recent_task = asyncio.create_task(agg.recent_activity(limit=10, source=sf))
            ready_task = asyncio.create_task(agg.ready_to_work(limit=5, source=sf))
            stale_task = asyncio.create_task(
                agg.stale_open_tasks(min_age_days=stale_days, limit=5, source=sf)
            )
        else:
            all_items_task = asyncio.create_task(
                self._svc.find_items(ItemQuery(limit=10_000, include_snoozed=True))
            )
            projects_task = asyncio.create_task(self._svc.list_projects())
            today_task = asyncio.create_task(self._svc.today())
            recent_task = asyncio.create_task(self._svc.recent_activity(limit=10))
            ready_task = asyncio.create_task(self._svc.ready_to_work(limit=5))
            stale_task = asyncio.create_task(
                self._svc.stale_open_tasks(min_age_days=stale_days, limit=5)
            )
        tags_task = asyncio.create_task(self._svc.list_tags())

        all_items = await all_items_task
        projects = await projects_task
        tags = await tags_task
        today_buckets = await today_task
        recent_events = await recent_task
        ready = await ready_task
        stale = await stale_task
        open_tasks = [i for i in all_items if i.is_task and not i.done]

        source_by_id = await self._build_source_map(agg)

        kpis = KPIStrip(
            items=len(all_items),
            open_tasks=len(open_tasks),
            projects=len(projects),
            tags=len(tags),
            overdue=len(today_buckets.overdue),
        )

        backlog = BacklogFocus(
            overdue=tuple(self._to_row(i, now, source_by_id) for i in today_buckets.overdue[:5]),
            due_today=tuple(
                self._to_row(i, now, source_by_id) for i in today_buckets.due_today[:5]
            ),
            ready_to_work=tuple(self._to_row(i, now, source_by_id) for i in ready[:5]),
            stale=tuple(self._to_row(i, now, source_by_id) for i in stale[:5]),
        )

        recent = tuple(
            ActivityEventRow(
                kind=e.kind,
                item_id=e.item_id,
                title=e.title,
                occurred_at=e.occurred_at,
                relative_label=format_relative_time(e.occurred_at, now=now),
                source=source_by_id.get(str(e.item_id), "local"),
            )
            for e in recent_events
        )

        project_counts = self._project_counts(all_items)
        proj_rows = sorted(
            (
                ProjectRow(
                    id=p.id,
                    name=p.name,
                    item_count=project_counts.get(p.id, _ProjectCount(total=0, open=0)).total,
                    open_count=project_counts.get(p.id, _ProjectCount(total=0, open=0)).open,
                )
                for p in projects
            ),
            key=lambda r: r.item_count,
            reverse=True,
        )
        projects_breakdown = ProjectsBreakdown(
            rows=tuple(proj_rows[:8]), total_projects=len(projects)
        )

        tag_counts = self._tag_counts(all_items, tags)
        tag_rows = sorted(
            (TagRow(name=t.name, item_count=tag_counts.get(t.id, 0)) for t in tags),
            key=lambda r: r.item_count,
            reverse=True,
        )
        tags_cloud = TagsCloud(tags=tuple(tag_rows[:15]), total_tags=len(tags))

        view = DashboardView(
            backend=backend_card,
            kpis=kpis,
            backlog=backlog,
            recent=recent,
            projects=projects_breakdown,
            tags=tags_cloud,
            is_empty=(kpis.items == 0 and not recent_events),
            sources=sources,
            active_source=source_filter,
        )

        logger.info(
            "dashboard_render",
            extra={
                "backend": backend_card.backend,
                "is_remote": backend_card.is_remote,
                "items": kpis.items,
                "projects": kpis.projects,
                "tags": kpis.tags,
                "last_sync_age_secs": (
                    int((now - backend_card.last_sync_at).total_seconds())
                    if backend_card.last_sync_at
                    else None
                ),
                "triggered_sync": backend_card.syncing,
            },
        )

        return view

    async def _build_backend_card(self, now: datetime) -> BackendCard:
        try:
            info = await self._svc.backend_info()
        except Exception as exc:
            logger.warning(
                "dashboard_backend_probe_failed",
                extra={"exc_class": type(exc).__name__},
            )
            return BackendCard(
                backend="?",
                identity_label="unreachable",
                is_remote=False,
                last_sync_at=None,
                last_sync_age_label=None,
                ratelimit_remaining=None,
                syncing=False,
                is_stale=False,
                error=type(exc).__name__,
            )

        identity_label = " · ".join(info["identity"].values()) or info["backend"]

        if not info["is_remote"]:
            return BackendCard(
                backend=info["backend"],
                identity_label=identity_label,
                is_remote=False,
                last_sync_at=None,
                last_sync_age_label=None,
                ratelimit_remaining=None,
                syncing=False,
                is_stale=False,
                error=None,
            )

        try:
            status = await self._svc.sync_status()
        except Exception as exc:
            logger.warning(
                "dashboard_sync_status_failed",
                extra={"exc_class": type(exc).__name__, "backend": info["backend"]},
            )
            return BackendCard(
                backend=info["backend"],
                identity_label=identity_label,
                is_remote=True,
                last_sync_at=None,
                last_sync_age_label=None,
                ratelimit_remaining=None,
                syncing=self._sync_lock.locked(),
                is_stale=True,
                error=type(exc).__name__,
            )

        last_raw = status.get("last_sync_at")
        last: datetime | None
        if last_raw is None:
            last = None
        elif isinstance(last_raw, datetime):
            last = last_raw
        elif isinstance(last_raw, str):
            try:
                last = datetime.fromisoformat(last_raw)
            except ValueError:
                logger.warning("dashboard_bad_last_sync_at", extra={"value": str(last_raw)[:80]})
                last = None
        else:
            last = None
        age_label = format_relative_time(last, now=now) if last else None
        stale_secs = self._settings.dashboard_stale_secs
        is_stale = last is None or (now - last).total_seconds() > stale_secs

        return BackendCard(
            backend=info["backend"],
            identity_label=identity_label,
            is_remote=True,
            last_sync_at=last,
            last_sync_age_label=age_label,
            ratelimit_remaining=status.get("ratelimit_remaining"),
            syncing=self._sync_lock.locked(),
            is_stale=is_stale,
            error=None,
        )

    async def _maybe_schedule_sync(self, card: BackendCard) -> None:
        if not card.is_remote:
            return
        if not card.is_stale:
            return
        if self._sync_lock.locked():
            return
        task = asyncio.create_task(self._run_sync())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def schedule_sync(self) -> bool:
        """Schedule a sync to run in the background.

        Returns True if a sync was scheduled, False if one was already in flight.
        Fire-and-forget — does not block the caller. Same lock semantics as the
        auto-sync trigger.
        """
        if self._sync_lock.locked():
            return False
        task = asyncio.create_task(self._run_sync())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return True

    async def sync(self) -> None:
        """Foreground sync — acquires the same lock as the background auto-sync."""
        async with self._sync_lock:
            await self._svc.sync()

    async def _run_sync(self) -> None:
        if self._sync_lock.locked():
            return
        async with self._sync_lock:
            t0 = datetime.now(UTC)
            try:
                await self._svc.sync()
            except Exception as exc:
                logger.warning(
                    "dashboard_sync_failed",
                    extra={
                        "exc_class": type(exc).__name__,
                        "duration_ms": int((datetime.now(UTC) - t0).total_seconds() * 1000),
                    },
                )
                return
            logger.info(
                "dashboard_sync_finish",
                extra={
                    "duration_ms": int((datetime.now(UTC) - t0).total_seconds() * 1000),
                    "outcome": "ok",
                },
            )

    def _to_row(self, item: Item, now: datetime, source_by_id: dict[str, str]) -> ItemRow:
        due_label = None
        if item.due_at:
            due_label = format_relative_time(item.due_at, now=now)
        age_label = format_relative_time(item.updated_at, now=now)
        return ItemRow(
            id=item.id,
            title=item.title,
            is_task=item.is_task,
            done=item.done,
            project_name=None,  # avoids N+1 project lookups per row
            tag_names=(),
            due_label=due_label,
            age_label=age_label,
            source=source_by_id.get(str(item.id), "local"),
        )

    async def _build_source_map(self, agg: AggregatorService | None) -> dict[str, str]:
        """Map item id → source name. Empty for non-aggregator services (all 'local')."""
        if agg is None:
            return {}
        rows = await agg._cache.find_items_raw(
            include_snoozed=True, include_archived=True, limit=10_000
        )
        return {str(r["id"]): str(r["source"]) for r in rows}

    def _project_counts(self, items: list[Item]) -> dict[ProjectId, _ProjectCount]:
        counts: dict[ProjectId, _ProjectCount] = {}
        for i in items:
            if not i.project_id:
                continue
            current = counts.get(i.project_id, _ProjectCount(total=0, open=0))
            counts[i.project_id] = _ProjectCount(
                total=current.total + 1,
                open=current.open + (1 if (i.is_task and not i.done) else 0),
            )
        return counts

    def _tag_counts(self, items: list[Item], tags: list[Tag]) -> dict[str, int]:
        counts: dict[str, int] = {t.id: 0 for t in tags}
        for i in items:
            for tag_id in i.tag_ids:
                if tag_id in counts:
                    counts[tag_id] += 1
        return counts


__all__ = [
    "ActivityEventRow",
    "BackendCard",
    "BacklogFocus",
    "DashboardService",
    "DashboardView",
    "ItemRow",
    "KPIStrip",
    "ProjectRow",
    "ProjectsBreakdown",
    "TagRow",
    "TagsCloud",
    "format_relative_time",
]
