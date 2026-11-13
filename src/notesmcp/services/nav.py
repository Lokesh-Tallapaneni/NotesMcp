"""Navigation read model: sidebar badges and the per-source status list."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.clock import start_of_day
from notesmcp.services.sources import source_state


async def nav_counts(agg: AggregatorService) -> dict[str, Any]:
    """Sidebar badges: open tasks, notes, items due today, live agents and source states."""
    now = datetime.now(UTC)
    start = start_of_day(now)
    tasks = await agg.cache.count_items(is_task=True, done=False, include_archived=False)
    notes = await agg.cache.count_items(is_task=False, include_archived=False)
    due_today = await agg.cache.count_item_rows(
        is_task=True, done=False, due_before=start + timedelta(days=1)
    )
    sources = [
        {
            "name": c.name,
            "state": "setup" if c.unconfigured else source_state(c.health),
            "age_secs": c.last_sync_age_secs,
            "remote": c.is_remote,
        }
        for c in await agg.list_sources(with_counts=False)
    ]
    return {
        "inbox": await agg.cache.count_unreviewed_changes(),
        "tasks": tasks,
        "notes": notes,
        "today": due_today,
        "sources": sources,
        "sources_attention": sum(1 for s in sources if s["state"] in {"setup", "failing", "stale"}),
    }
