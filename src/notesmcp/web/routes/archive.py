"""Permanent delete for archived items (admin only; HTTP-only, never an MCP tool)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.archive_purge import empty_archive, purge_items
from notesmcp.core.errors import ValidationError
from notesmcp.web.deps import get_aggregator

router = APIRouter(tags=["archive"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]
MAX_PURGE_IDS = 500
CONFIRM_EMPTY = "EMPTY ARCHIVE"


@router.post("/api/archive/delete")
async def delete_for_good(agg: _Agg, ids: Annotated[list[str], Body(embed=True)]) -> dict[str, Any]:
    """Delete archived local items for good. Synced, unarchived and unknown ids are skipped."""
    if not ids:
        raise ValidationError(field="ids", reason="choose at least one archived item")
    if len(ids) > MAX_PURGE_IDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_PURGE_IDS} items at once")
    result = await purge_items(agg, ids)
    return {"deleted": result.deleted, "skipped": result.skipped}


@router.post("/api/archive/empty")
async def empty(agg: _Agg, confirm: Annotated[str, Body(embed=True)]) -> dict[str, Any]:
    """Delete every archived local item; the body must confirm with the exact phrase."""
    if confirm != CONFIRM_EMPTY:
        raise ValidationError(field="confirm", reason=f"type {CONFIRM_EMPTY!r} to confirm")
    result = await empty_archive(agg)
    return {"deleted": result.deleted, "skipped": result.skipped}


__all__ = ["CONFIRM_EMPTY", "router"]
