"""Permanent delete for archived items (admin only; HTTP-only, never an MCP tool)."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.archive_purge import empty_archive, purge_items
from notesmcp.core import limits
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_ids
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import PurgeResponse

router = APIRouter(prefix="/archive", tags=["archive"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]
MAX_PURGE_IDS = limits.MAX_PURGE_IDS
CONFIRM_EMPTY = "EMPTY ARCHIVE"


@router.delete("/items")
async def delete_for_good(agg: _Agg, ids: list[str] | None = None) -> PurgeResponse:
    """Delete archived local items for good. Synced, unarchived and unknown ids are skipped."""
    if not ids:
        raise ValidationError(field="ids", reason="choose at least one archived item")
    if len(ids) > MAX_PURGE_IDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_PURGE_IDS} items at once")
    result = await purge_items(agg, [str(i) for i in as_item_ids(ids)])
    return PurgeResponse(deleted=result.deleted, skipped=result.skipped)


@router.delete("")
async def empty(agg: _Agg, confirm: str | None = None) -> PurgeResponse:
    """Delete every archived local item; ``confirm`` must be the exact phrase."""
    if confirm != CONFIRM_EMPTY:
        raise ValidationError(field="confirm", reason=f"type {CONFIRM_EMPTY!r} to confirm")
    result = await empty_archive(agg)
    return PurgeResponse(deleted=result.deleted, skipped=result.skipped)


__all__ = ["CONFIRM_EMPTY", "router"]
