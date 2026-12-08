"""Navigation read model: sidebar badges and the per-source status list."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.services._shared import BACK_FROM_SNOOZE_SHOWN
from notesmcp.services.catalog import source_display


class NavCounts(TypedDict):
    inbox: int
    review: int
    unsorted: int
    tasks: int
    notes: int
    today: int
    sources: list[dict[str, Any]]
    sources_attention: int
    timezone: str
    timezone_source: str


async def nav_counts(agg: AggregatorService) -> NavCounts:
    """Sidebar badges: open tasks, notes, items due today, live agents and source states.

    ``timezone`` names the zone whose calendar day "today" means.
    """
    day = agg.local_day
    today = day.today()
    start = day.start_of(today)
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
    attention = sum(
        1 for s in sources if s["state"] in {"not_configured", "never_synced", "failing", "stale"}
    )
    return {
        "inbox": await _inbox_count(agg, start, tomorrow, attention),
        "review": await agg.cache.count_unreviewed_changes(),
        "unsorted": await agg.cache.count_item_rows(
            is_task=True, done=False, no_project=True, has_due=False
        ),
        "tasks": tasks,
        "notes": notes,
        "today": due_today,
        "sources": sources,
        "sources_attention": attention,
        "timezone": day.zone_name,
        "timezone_source": agg.settings.timezone_source,
    }


async def _inbox_count(
    agg: AggregatorService, start: datetime, tomorrow: datetime, sources_attention: int
) -> int:
    """The legacy mixed number (agent changes, source problems, due items, snooze returns).

    The web app now shows ``review`` and ``unsorted`` instead; the Android Inbox still reads this.
    """
    count = agg.cache.count_item_rows
    due: dict[str, Any] = {"is_task": True, "done": False, "due_before": tomorrow}
    waking = (start, agg.local_day.now())
    act_now = await count(**due)
    # Woke today and not already counted as due: the due filter plus the window up to now.
    back = await count(snoozed_between=waking, include_snoozed=True) - await count(
        **due, snoozed_between=waking
    )
    return (
        await agg.cache.count_unreviewed_changes()
        + sources_attention
        + act_now
        + min(back, BACK_FROM_SNOOZE_SHOWN)
    )
