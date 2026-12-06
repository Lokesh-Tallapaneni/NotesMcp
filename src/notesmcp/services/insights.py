"""Workspace-wide counts for pages that used to load thousands of items and count in Python.

Every figure is a SQL aggregate over the unified cache.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import ItemTally

__all__ = ["DashboardAggregates", "dashboard_aggregates", "project_counts", "tag_counts"]


async def tag_counts(
    svc: AggregatorService, *, source: str | None = None, include_archived: bool = True
) -> dict[str, int]:
    """``{tag_id: number of items}``."""
    return await svc.cache.count_items_per_tag(source=source, include_archived=include_archived)


async def project_counts(
    svc: AggregatorService, *, include_archived: bool = False
) -> tuple[dict[str, int], dict[str, int]]:
    """``(total per project, open tasks per project)`` keyed by project id."""
    tally = await svc.cache.count_by("project_id", include_archived=include_archived)
    return (
        {k: v.total for k, v in tally.items()},
        {k: v.open_tasks for k, v in tally.items()},
    )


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
    svc: AggregatorService, *, source: str | None, now: datetime, window_days: int
) -> DashboardAggregates:
    """Everything the dashboard counts, without materialising items; days are local days."""
    day = svc.local_day
    since = day.start_of(day.date_of(now) - timedelta(days=window_days))
    cache = svc.cache
    by_source = await cache.count_by("source", source=source)
    return DashboardAggregates(
        items_total=sum(t.total for t in by_source.values()),
        open_tasks=sum(t.open_tasks for t in by_source.values()),
        projects=await cache.count_by("project_id", source=source),
        tags=await cache.count_items_per_tag(source=source, include_archived=False),
        by_source=by_source,
        created_daily=await cache.count_by_day(
            "created_at", since=since, zone=day.zone_name, source=source
        ),
        completed_daily=await cache.count_by_day(
            "done_at", since=since, zone=day.zone_name, source=source
        ),
    )
