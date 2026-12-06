"""Navigation read model: sidebar badges and the per-source status list."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.services._shared import BACK_FROM_SNOOZE_SHOWN
from notesmcp.services.catalog import source_display


async def nav_counts(agg: AggregatorService) -> dict[str, Any]:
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
    act_now = await agg.cache.find_item_rows(
        is_task=True, done=False, due_before=tomorrow, limit=NO_LIMIT, projection="summary"
    )
    listed = {str(r["id"]) for r in act_now}
    woken = await agg.cache.find_item_rows(
        snoozed_between=(start, tomorrow),
        include_snoozed=True,
        limit=NO_LIMIT,
        projection="summary",
    )
    back = sum(1 for r in woken if str(r["id"]) not in listed)
    return (
        await agg.cache.count_unreviewed_changes()
        + sources_attention
        + len(act_now)
        + min(back, BACK_FROM_SNOOZE_SHOWN)
    )
