"""Review queue: changes made through API keys that nobody has accepted or reverted yet."""

from __future__ import annotations

import json
from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.web.deps import get_aggregator

router = APIRouter(tags=["inbox"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/api/inbox/changes")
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


@router.post("/api/inbox/changes/{change_id}/accept")
async def accept_change(agg: _Agg, change_id: int) -> dict[str, bool]:
    await agg.accept_change(change_id)
    return {"ok": True}


@router.post("/api/inbox/changes/{change_id}/revert")
async def revert_change(agg: _Agg, change_id: int) -> dict[str, bool]:
    """Restore the values the change replaced (refused if the item changed again since)."""
    await agg.revert_change(change_id)
    return {"ok": True}


@router.post("/api/inbox/changes/accept-all")
async def accept_all(agg: _Agg) -> dict[str, int]:
    accepted = 0
    for row in await agg.cache.list_unreviewed_changes(limit=500):
        await agg.accept_change(int(row["id"]))
        accepted += 1
    return {"accepted": accepted}


__all__ = ["router"]
