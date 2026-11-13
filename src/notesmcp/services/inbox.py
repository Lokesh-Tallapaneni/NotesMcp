"""The review queue and the activity feed built from the change log."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import ensure_may_bulk_review

MAX_REVIEW_ROWS = 500
MAX_FEED_ROWS = 200


def _change_row(r: dict[str, Any]) -> dict[str, Any]:
    """The fields every change-log entry shows, whichever list it appears in."""
    return {
        "id": r["id"],
        "item_id": r["item_id"],
        "item_title": r["item_title"],
        "source": r["item_source"],
        "op": r["op"],
        "actor": r["actor_label"],
        "at": r["at"],
    }


async def unreviewed_changes(agg: AggregatorService, limit: int) -> dict[str, Any]:
    """Unreviewed changes by API keys, newest first, each with the field-by-field diff."""
    rows = await agg.cache.list_unreviewed_changes(limit=max(1, min(limit, MAX_REVIEW_ROWS)))
    return {
        "count": await agg.cache.count_unreviewed_changes(),
        "changes": [{**_change_row(r), "diff": json.loads(r["diff"])} for r in rows],
    }


def _refused_scope(op: str) -> str | None:
    """The scope a refused write needed (ops look like ``refused:mark_done:write``)."""
    parts = op.split(":")
    return parts[2] if parts[0] == "refused" and len(parts) == 3 else None


async def activity_feed(
    agg: AggregatorService, *, limit: int, offset: int, days: int
) -> dict[str, Any]:
    """Every logged change (who, what, when, diff, review state), newest first."""
    limit = max(1, min(limit, MAX_FEED_ROWS))
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))
    rows = await agg.cache.list_changes(limit=limit + 1, offset=max(0, offset), since=since)
    human = set(agg.cache.HUMAN_ACTORS)
    return {
        "has_more": len(rows) > limit,
        "events": [
            {
                **_change_row(r),
                "is_agent": r["actor_prefix"] not in human,
                "diff": json.loads(r["diff"]) if r["diff"] else None,
                "review": r["review_state"],
                "refused": str(r["op"]).startswith("refused:"),
                "needed": _refused_scope(str(r["op"])),
                "revertable": bool(r["diff"])
                and r["reviewed_at"] is None
                and r["actor_prefix"] not in human,
            }
            for r in rows[:limit]
        ],
    }


async def accept_all(agg: AggregatorService) -> int:
    """Accept every unreviewed change; returns how many. Agent keys are refused."""
    ensure_may_bulk_review()
    return await agg.cache.accept_unreviewed_changes(limit=MAX_REVIEW_ROWS)
