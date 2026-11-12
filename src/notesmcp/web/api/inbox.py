"""Review queue: changes made through API keys that nobody has accepted or reverted yet."""

from __future__ import annotations

import json
from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/inbox", tags=["inbox"])
activity_router = APIRouter(prefix="/activity", tags=["inbox"])
routers = (router, activity_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/changes")
async def list_changes(agg: _Agg, limit: int = 100) -> dict[str, Any]:
    """Unreviewed changes by API keys, newest first, each with the field-by-field diff."""
    rows = await agg.cache.list_unreviewed_changes(limit=max(1, min(limit, 500)))
    return {
        "count": await agg.cache.count_unreviewed_changes(),
        "changes": [
            {
                "id": r["id"],
                "item_id": r["item_id"],
                "item_title": r["item_title"],
                "source": r["item_source"],
                "op": r["op"],
                "actor": r["actor_label"],
                "at": r["at"],
                "diff": json.loads(r["diff"]),
            }
            for r in rows
        ],
    }


def _refused_scope(op: str) -> str | None:
    """The scope a refused write needed (ops look like ``refused:mark_done:write``)."""
    parts = op.split(":")
    return parts[2] if parts[0] == "refused" and len(parts) == 3 else None


@activity_router.get("/feed")
async def activity_feed(
    agg: _Agg, limit: int = 50, offset: int = 0, days: int = 30
) -> dict[str, Any]:
    """Every logged change (who, what, when, diff, review state), newest first."""
    from datetime import UTC, datetime, timedelta

    limit = max(1, min(limit, 200))
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))
    rows = await agg.cache.list_changes(limit=limit + 1, offset=max(0, offset), since=since)
    human = set(agg.cache.HUMAN_ACTORS)
    return {
        "has_more": len(rows) > limit,
        "events": [
            {
                "id": r["id"],
                "item_id": r["item_id"],
                "item_title": r["item_title"],
                "source": r["item_source"],
                "op": r["op"],
                "actor": r["actor_label"],
                "is_agent": r["actor_prefix"] not in human,
                "at": r["at"],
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


@router.post("/changes/{change_id}/accept")
async def accept_change(agg: _Agg, change_id: int) -> dict[str, bool]:
    await agg.accept_change(change_id)
    return {"ok": True}


@router.post("/changes/{change_id}/revert")
async def revert_change(agg: _Agg, change_id: int) -> dict[str, bool]:
    """Restore the values the change replaced (refused if the item changed again since)."""
    await agg.revert_change(change_id)
    return {"ok": True}


@router.post("/changes/accept-all")
async def accept_all(agg: _Agg) -> dict[str, int]:
    accepted = 0
    for row in await agg.cache.list_unreviewed_changes(limit=500):
        await agg.accept_change(int(row["id"]))
        accepted += 1
    return {"accepted": accepted}


__all__ = ["router"]
