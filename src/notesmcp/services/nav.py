"""Navigation read model: sidebar badges and the per-source status list."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import NO_LIMIT


async def nav_counts(agg: AggregatorService) -> dict[str, Any]:
    """Sidebar badges: open tasks, notes, items due today, live agents and source states."""
    now = datetime.now(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tasks = await agg.cache.count_items(is_task=True, done=False, include_archived=False)
    notes = await agg.cache.count_items(is_task=False, include_archived=False)
    today_rows = await agg.cache.find_item_rows(
        is_task=True,
        done=False,
        due_before=start + timedelta(days=1),
        limit=NO_LIMIT,
    )
    sources = [
        {
            "name": c.name,
            "state": (
                "setup"
                if c.unconfigured
                else {"red": "failing", "amber": "stale", "green": "ok"}.get(c.health, "ok")
            ),
            "age_secs": c.last_sync_age_secs,
            "remote": c.is_remote,
        }
        for c in await agg.list_sources()
    ]
    return {
        "inbox": await agg.cache.count_unreviewed_changes(),
        "tasks": tasks,
        "notes": notes,
        "today": len(today_rows),
        "sources": sources,
        "sources_attention": sum(1 for s in sources if s["state"] in {"setup", "failing", "stale"}),
    }
