"""Aggregator + value objects for the /dashboard view.

The service holds an asyncio.Lock used by the auto-sync trigger to prevent
two overlapping /dashboard reloads from each kicking off their own
adapter.sync(). The lock is the only mutable state on the service; the
DashboardView and its sub-dataclasses are immutable.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from notesmcp.aggregator.provider import SourceCard
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, ItemQuery, Tag
from notesmcp.core.relationships import longest_waiting_chain, open_blockers
from notesmcp.core.views import ActivityKind

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from notesmcp.aggregator import AggregatorService
    from notesmcp.config import Settings
    from notesmcp.core.services import ItemService
    from notesmcp.core.views import ActivityEvent

_BUCKET_FETCH_LIMIT = 50

logger = logging.getLogger(__name__)


def format_relative_time(then: datetime, *, now: datetime | None = None) -> str:
    """Render `then` as 'just now' / '4m ago' / '2h ago' / '3d ago'."""
    now = now or datetime.now(UTC)
    # Legacy DBs (and CSV imports) can hand us naive timestamps. Treat them
    # as UTC so the subtraction below never trips ``TypeError: can't subtract
    # offset-naive and offset-aware datetimes``.
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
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
    error_class: str | None = None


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
    blocked: tuple[ItemRow, ...] = ()


@dataclass(frozen=True, slots=True)
class WaitingChains:
    """The longest run of open items each waiting on the previous one, plus how many are blocked."""

    chain: tuple[tuple[str, str], ...]
    blocked_total: int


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
class VelocityWindow:
    """14-day activity trend — created vs completed per day, oldest-first.

    Rendered as a small SVG bar chart on the dashboard. `days_labels` are
    the M/D short dates for the x-axis (also 14 slots). `max_daily` bounds
    the y-axis so bars scale together.
    """

    created: tuple[int, ...]
    completed: tuple[int, ...]
    days_labels: tuple[str, ...]
    max_daily: int
    total_created: int
    total_completed: int
    # Week-over-week: this-week counts + delta vs prior week (positive means
    # more activity than last week). Signed ints so the template can render
    # ▲ / ▼ with colour.
    week_created: int = 0
    week_completed: int = 0
    week_created_delta: int = 0
    week_completed_delta: int = 0


@dataclass(frozen=True, slots=True)
class SourceLoadRow:
    """One row in the "workload by source" analytics widget."""

    source: str
    total: int
    open: int
    done: int


@dataclass(frozen=True, slots=True)
class SourceLoad:
    """Per-source item breakdown, ordered by total item count desc."""

    rows: tuple[SourceLoadRow, ...]
    max_total: int


@dataclass(frozen=True, slots=True)
class DashboardView:
    backend: BackendCard
    kpis: KPIStrip
    backlog: BacklogFocus
    recent: tuple[ActivityEventRow, ...]
    projects: ProjectsBreakdown
    tags: TagsCloud
    is_empty: bool
    velocity: VelocityWindow | None = None
    source_load: SourceLoad | None = None
    sources: tuple[SourceCard, ...] = ()
    active_source: str | None = None
    waiting: WaitingChains | None = None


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
        from notesmcp.aggregator import AggregatorService

        now = datetime.now(UTC)

        agg: AggregatorService | None = (
            self._svc if isinstance(self._svc, AggregatorService) else None
        )
        # On-access freshness kick. Non-blocking; the view still renders from
        # cache. Background syncs land before the next page load.
        if agg is not None:
            await agg.kick_stale_syncs()

        backend_card = await self._build_backend_card(now)
        await self._maybe_schedule_sync(backend_card)
        sources: tuple[SourceCard, ...] = ()
        if agg is not None:
            # Hide unconfigured sources — the source strip should show what
            # the user actually connected, not the catalogue of what could be.
            # A separate "Connect a source" affordance lives in /settings.
            sources = tuple(s for s in await agg.list_sources() if not s.unconfigured)

        sf: str | None = source_filter if agg is not None else None

        stale_days = self._settings.dashboard_stale_task_days
        all_items_task = asyncio.create_task(
            self._svc.find_items(ItemQuery(limit=10_000, include_snoozed=True), source=sf)
        )
        projects_task = asyncio.create_task(self._svc.list_projects(source=sf))
        today_task = asyncio.create_task(self._svc.today(source=sf))
        recent_task = asyncio.create_task(self._svc.recent_activity(limit=10, source=sf))
        ready_task = asyncio.create_task(
            self._svc.ready_to_work(limit=_BUCKET_FETCH_LIMIT, source=sf)
        )
        stale_task = asyncio.create_task(
            self._svc.stale_open_tasks(
                min_age_days=stale_days, limit=_BUCKET_FETCH_LIMIT, source=sf
            )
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

        recent_source_by_id = await self._recent_source_map(agg, recent_events)

        kpis = KPIStrip(
            items=len(all_items),
            open_tasks=len(open_tasks),
            projects=len(projects),
            tags=len(tags),
            overdue=len(today_buckets.overdue),
        )

        # Overdue > due today > ready > stale: each item shows in its first bucket only.
        seen: set[str] = set()

        def take(items: Iterable[Item]) -> tuple[ItemRow, ...]:
            rows: list[ItemRow] = []
            for item in items:
                if str(item.id) in seen:
                    continue
                seen.add(str(item.id))
                rows.append(self._to_row(item, now))
            return tuple(rows[:5])

        blocked_items: list[Item] = []
        waiting: WaitingChains | None = None
        if agg is not None:
            graph = await agg.relationship_graph()
            blocked_ids = {
                n.id for n in graph.nodes.values() if not n.done and open_blockers(graph, n.id)
            }
            by_id = {str(i.id): i for i in all_items}
            blocked_items = [by_id[i] for i in sorted(blocked_ids) if i in by_id]
            chain = longest_waiting_chain(graph)
            waiting = WaitingChains(
                chain=tuple((n.id, n.title) for n in chain), blocked_total=len(blocked_ids)
            )

        backlog = BacklogFocus(
            overdue=take(today_buckets.overdue),
            due_today=take(today_buckets.due_today),
            blocked=take(blocked_items),
            ready_to_work=take(ready),
            stale=take(stale),
        )

        recent = tuple(
            ActivityEventRow(
                kind=e.kind,
                item_id=e.item_id,
                title=e.title,
                occurred_at=e.occurred_at,
                relative_label=format_relative_time(e.occurred_at, now=now),
                source=recent_source_by_id.get(str(e.item_id), "local"),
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

        velocity = self._build_velocity(all_items, now, window_days=14)
        source_load = self._build_source_load(all_items)

        view = DashboardView(
            backend=backend_card,
            kpis=kpis,
            backlog=backlog,
            recent=recent,
            projects=projects_breakdown,
            tags=tags_cloud,
            is_empty=(kpis.items == 0 and not recent_events),
            velocity=velocity,
            source_load=source_load,
            sources=sources,
            active_source=source_filter,
            waiting=waiting,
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
        from notesmcp.aggregator import AggregatorService

        info = await self._svc.backend_info()

        # Prefer a configured-only label over the raw comma-blob so the card
        # reads "github · notion · todoist" (what the user connected) instead
        # of "azure,dropbox,gdrive,github,local,notion,s3,todoist" (the whole
        # provider catalogue). Fall back to the raw identity for non-aggregator
        # backends that don't expose list_sources.
        identity_label = " · ".join(info["identity"].values()) or info["backend"]
        backend_label = info["backend"]
        if isinstance(self._svc, AggregatorService):
            try:
                configured = [s.name for s in await self._svc.list_sources() if not s.unconfigured]
                if configured:
                    joined = " · ".join(configured)
                    identity_label = joined
                    backend_label = joined
            except Exception as exc:
                # F14: a cosmetic label falling back is fine — silently
                # swallowing the failure is not. Log at WARNING so operators
                # see the source-listing failure without breaking the page.
                logger.warning(
                    "dashboard_source_labels_failed",
                    extra={"exc_class": type(exc).__name__},
                    exc_info=True,
                )

        if not info["is_remote"]:
            return BackendCard(
                backend=backend_label,
                identity_label=identity_label,
                is_remote=False,
                last_sync_at=None,
                last_sync_age_label=None,
                ratelimit_remaining=None,
                syncing=False,
                is_stale=False,
            )

        try:
            status = await self._svc.sync_status()
        except sqlite3.OperationalError as exc:
            # Transient DB lock — surface as "check failed", not "data is stale".
            logger.warning(
                "dashboard_sync_status_failed",
                extra={"exc_class": type(exc).__name__, "backend": info["backend"]},
            )
            return BackendCard(
                backend=backend_label,
                identity_label=identity_label,
                is_remote=True,
                last_sync_at=None,
                last_sync_age_label=None,
                ratelimit_remaining=None,
                syncing=self._sync_lock.locked(),
                is_stale=False,
                error_class=type(exc).__name__,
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
        # Naive timestamps (legacy DBs, partial ISO strings) get assumed-UTC
        # so the downstream subtractions never raise.
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        age_label = format_relative_time(last, now=now) if last else None
        stale_secs = self._settings.dashboard_stale_secs
        is_stale = last is None or (now - last).total_seconds() > stale_secs

        return BackendCard(
            backend=backend_label,
            identity_label=identity_label,
            is_remote=True,
            last_sync_at=last,
            last_sync_age_label=age_label,
            ratelimit_remaining=status.get("ratelimit_remaining"),
            syncing=self._sync_lock.locked(),
            is_stale=is_stale,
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

    def _to_row(self, item: Item, now: datetime) -> ItemRow:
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
            source=item.source,
        )

    async def _recent_source_map(
        self, agg: AggregatorService | None, recent_events: Sequence[ActivityEvent]
    ) -> dict[str, str]:
        """Source name per recent-activity item id — a targeted lookup, not a scan.

        Item rows carry their own ``source`` (used directly in ``_to_row``);
        only ``ActivityEvent`` rows lack it, and there are at most a handful.
        """
        if agg is None or not recent_events:
            return {}
        ids = [str(e.item_id) for e in recent_events]
        return await agg.cache.source_map_for_ids(ids)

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

    def _build_velocity(
        self, items: list[Item], now: datetime, *, window_days: int = 14
    ) -> VelocityWindow:
        """Bucket item.created_at + item.done_at over the trailing N days.

        Returned arrays are oldest-first so the SVG can render left-to-right
        without reversing on the frontend. Missing days render as zero-height
        bars, which is a real signal (nothing happened) rather than a gap.
        """
        created = [0] * window_days
        completed = [0] * window_days
        for it in items:
            for ts, bucket in ((it.created_at, created), (it.done_at, completed)):
                if ts is None:
                    continue
                stamp = ts if ts.tzinfo else ts.replace(tzinfo=UTC)
                age = (now.date() - stamp.date()).days
                if 0 <= age < window_days:
                    bucket[window_days - 1 - age] += 1
        # M/D labels for x-axis; show every other one so the chart isn't crowded.
        labels: list[str] = []
        for i in range(window_days):
            d = (now - timedelta(days=window_days - 1 - i)).date()
            labels.append(f"{d.month}/{d.day}" if i % 2 == 0 else "")
        max_daily = max([*created, *completed, 1])
        # Week-over-week: assumes window_days >= 14 (last 7 vs previous 7).
        week_created = sum(created[-7:])
        prev_week_created = sum(created[-14:-7]) if window_days >= 14 else 0
        week_completed = sum(completed[-7:])
        prev_week_completed = sum(completed[-14:-7]) if window_days >= 14 else 0
        return VelocityWindow(
            created=tuple(created),
            completed=tuple(completed),
            days_labels=tuple(labels),
            max_daily=max_daily,
            total_created=sum(created),
            total_completed=sum(completed),
            week_created=week_created,
            week_completed=week_completed,
            week_created_delta=week_created - prev_week_created,
            week_completed_delta=week_completed - prev_week_completed,
        )

    def _build_source_load(self, items: list[Item]) -> SourceLoad:
        """Bucket every item by its source; return rows ordered by total desc.

        Sources that contribute nothing are omitted — the widget shows what
        the workload actually distributes across, not the catalogue.
        """
        counts: dict[str, dict[str, int]] = {}
        for it in items:
            src = it.source or "local"
            bucket = counts.setdefault(src, {"total": 0, "open": 0, "done": 0})
            bucket["total"] += 1
            if it.done:
                bucket["done"] += 1
            else:
                bucket["open"] += 1
        rows = tuple(
            sorted(
                (
                    SourceLoadRow(source=s, total=c["total"], open=c["open"], done=c["done"])
                    for s, c in counts.items()
                ),
                key=lambda r: (-r.total, r.source),
            )
        )
        return SourceLoad(rows=rows, max_total=max((r.total for r in rows), default=1))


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
    "SourceLoad",
    "SourceLoadRow",
    "TagRow",
    "TagsCloud",
    "VelocityWindow",
    "format_relative_time",
]
