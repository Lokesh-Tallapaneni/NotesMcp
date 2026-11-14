"""Workspace-wide counts for pages that used to load thousands of items and count in Python.

With the aggregator every figure is a SQL aggregate. The single-adapter ``ItemService`` mode (no
SQL access) keeps a bounded in-memory fallback so it still renders.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import ItemTally
from notesmcp.core.models import ItemQuery
from notesmcp.services.types import WriteService

__all__ = ["DashboardAggregates", "dashboard_aggregates", "project_counts", "tag_counts"]

_FALLBACK_SCAN_CAP = 10_000


async def _scan(svc: WriteService, *, include_archived: bool) -> list:  # type: ignore[type-arg]
    return list(
        await svc.find_items(
            ItemQuery(
                limit=_FALLBACK_SCAN_CAP, include_snoozed=True, include_archived=include_archived
            )
        )
    )


async def tag_counts(
    svc: WriteService, *, source: str | None = None, include_archived: bool = True
) -> dict[str, int]:
    """``{tag_id: number of items}``."""
    if isinstance(svc, AggregatorService):
        return await svc.cache.tag_counts(source=source, include_archived=include_archived)
    counts: Counter[str] = Counter()
    for item in await _scan(svc, include_archived=include_archived):
        for tag_id in item.tag_ids or ():
            counts[str(tag_id)] += 1
    return dict(counts)


async def project_counts(
    svc: WriteService, *, include_archived: bool = False
) -> tuple[dict[str, int], dict[str, int]]:
    """``(total per project, open tasks per project)`` keyed by project id."""
    if isinstance(svc, AggregatorService):
        tally = await svc.cache.tally_by("project_id", include_archived=include_archived)
        return (
            {k: v.total for k, v in tally.items()},
            {k: v.open_tasks for k, v in tally.items()},
        )
    total: Counter[str] = Counter()
    open_tasks: Counter[str] = Counter()
    for item in await _scan(svc, include_archived=include_archived):
        if not item.project_id:
            continue
        pid = str(item.project_id)
        total[pid] += 1
        if item.is_task and not item.done:
            open_tasks[pid] += 1
    return dict(total), dict(open_tasks)


@dataclass(slots=True)
class DashboardAggregates:
    items_total: int = 0
    open_tasks: int = 0
    projects: dict[str, ItemTally] = field(default_factory=dict)
    tags: dict[str, int] = field(default_factory=dict)
    by_source: dict[str, ItemTally] = field(default_factory=dict)
    created_daily: dict[str, int] = field(default_factory=dict)
    completed_daily: dict[str, int] = field(default_factory=dict)


async def dashboard_aggregates(
    svc: WriteService, *, source: str | None, now: datetime, window_days: int
) -> DashboardAggregates:
    """Everything the dashboard counts, without materialising items; days are local days."""
    day = svc.local_day
    since = day.start_of(day.date_of(now) - timedelta(days=window_days))
    if isinstance(svc, AggregatorService):
        cache = svc.cache
        by_source = await cache.tally_by("source", source=source)
        return DashboardAggregates(
            items_total=sum(t.total for t in by_source.values()),
            open_tasks=sum(t.open_tasks for t in by_source.values()),
            projects=await cache.tally_by("project_id", source=source),
            tags=await cache.tag_counts(source=source, include_archived=False),
            by_source=by_source,
            created_daily=await cache.daily_counts(
                "created_at", since=since, zone=day.zone_name, source=source
            ),
            completed_daily=await cache.daily_counts(
                "done_at", since=since, zone=day.zone_name, source=source
            ),
        )

    agg = DashboardAggregates()
    projects: dict[str, list[int]] = {}
    sources: dict[str, list[int]] = {}
    tags: Counter[str] = Counter()
    created: Counter[str] = Counter()
    completed: Counter[str] = Counter()
    for item in await _scan(svc, include_archived=False):
        agg.items_total += 1
        is_open_task = item.is_task and not item.done
        agg.open_tasks += int(is_open_task)
        for key, groups in (
            (str(item.project_id) if item.project_id else None, projects),
            (item.source or "local", sources),
        ):
            if key is None:
                continue
            g = groups.setdefault(key, [0, 0, 0, 0])
            g[0] += 1
            g[1] += int(not item.done)
            g[2] += int(is_open_task)
            g[3] += int(item.done)
        for tag_id in item.tag_ids or ():
            tags[str(tag_id)] += 1
        created[day.date_of(item.created_at).isoformat()] += 1
        if item.done_at is not None:
            completed[day.date_of(item.done_at).isoformat()] += 1
    agg.projects = {k: ItemTally(*v) for k, v in projects.items()}
    agg.by_source = {k: ItemTally(*v) for k, v in sources.items()}
    agg.tags = dict(tags)
    agg.created_daily = dict(created)
    agg.completed_daily = dict(completed)
    return agg
