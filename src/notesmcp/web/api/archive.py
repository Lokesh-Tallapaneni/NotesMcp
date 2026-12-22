"""Permanent delete for archived items (admin only; HTTP-only, never an MCP tool)."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body

from notesmcp.aggregator.archive_purge import empty_archive, purge_items
from notesmcp.core import limits
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_ids
from notesmcp.web.deps import Agg, Flag, needs_scope, read_flag
from notesmcp.web.schemas import PurgeResponse

router = APIRouter(prefix="/archive", tags=["archive"])

MAX_PURGE_IDS = limits.MAX_PURGE_IDS
CONFIRM_EMPTY = "EMPTY ARCHIVE"


# The ids ride in a JSON body: 500 of them in a query string outgrow a proxy's request line.
@router.post("/purge", dependencies=[needs_scope("admin")])
async def delete_for_good(
    agg: Agg,
    ids: Annotated[list[str] | None, Body(None, embed=True)] = None,
    all: Annotated[Flag, Body(None, embed=True)] = None,
    confirm: Annotated[str | None, Body(None, embed=True)] = None,
) -> PurgeResponse:
    """Delete archived local items for good: the ``ids`` given, or with ``all`` true and the
    exact ``confirm`` phrase every one. Synced, unarchived and unknown ids are skipped."""
    everything = all is not None and read_flag(all, "all")
    if all is not None and not everything:
        raise ValidationError(field="all", reason="send all: true, or ids")
    if everything:
        if ids is not None:
            raise ValidationError(field="ids", reason="send ids or all, not both")
        if confirm != CONFIRM_EMPTY:
            raise ValidationError(field="confirm", reason=f"type {CONFIRM_EMPTY!r} to confirm")
        result = await empty_archive(agg)
    else:
        if not ids:
            raise ValidationError(field="ids", reason="choose at least one archived item")
        if len(ids) > MAX_PURGE_IDS:
            raise ValidationError(field="ids", reason=f"at most {MAX_PURGE_IDS} items at once")
        result = await purge_items(agg, [str(i) for i in as_item_ids(ids)])
    return PurgeResponse(deleted=result.deleted, skipped=result.skipped)


__all__ = ["CONFIRM_EMPTY", "router"]
