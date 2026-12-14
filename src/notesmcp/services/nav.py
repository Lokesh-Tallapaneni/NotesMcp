"""Navigation read model: sidebar badges and the per-source status list."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.services.agent_chat_views import count_waiting
from notesmcp.services.catalog import source_display


class NavCounts(TypedDict):
    review: int
    unsorted: int
    tasks: int
    notes: int
    today: int
    agents: int
    sources: list[dict[str, Any]]
    sources_attention: int
    timezone: str
    timezone_source: str


async def nav_counts(agg: AggregatorService) -> NavCounts:
    """Sidebar badges: open tasks, notes, items due today, agents' messages to approve, sources.

    ``timezone`` names the zone whose calendar day "today" means.
    """
    day = agg.local_day
    today = day.today()
    tomorrow = day.start_of(today + timedelta(days=1))
    # Each badge counts through the same filters as the list it opens: the Tasks page lists snoozed
    # tasks, Today and the Notes list hide them until they wake, and none show archived projects.
    tasks = await agg.cache.count_item_rows(is_task=True, done=False, include_snoozed=True)
    notes = await agg.cache.count_item_rows(is_task=False)
    due_today = await agg.cache.count_item_rows(is_task=True, done=False, due_before=tomorrow)
    sources = [
        {
            "name": c.name,
            "state": c.state,
            "last_sync_age_secs": c.last_sync_age_secs,
            "is_remote": c.is_remote,
            **source_display(c.name),
        }
        for c in await agg.list_sources(with_counts=False)
    ]
    # A provider never connected is one Settings offers, not one that needs you.
    attention = sum(1 for s in sources if s["state"] in {"never_synced", "failing", "stale"})
    return {
        "review": await agg.cache.count_unreviewed_changes(),
        "unsorted": await agg.cache.count_item_rows(**agg.inbox_query().row_filters()),
        "tasks": tasks,
        "notes": notes,
        "today": due_today,
        "agents": await count_waiting(agg.cache),
        "sources": sources,
        "sources_attention": attention,
        "timezone": day.zone_name,
        "timezone_source": agg.settings.timezone_source,
    }
