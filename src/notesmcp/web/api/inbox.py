"""Review queue: changes made through API keys that nobody has accepted or reverted yet."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import require_scope
from notesmcp.services import inbox as service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/inbox", tags=["inbox"])
activity_router = APIRouter(prefix="/activity", tags=["inbox"])
routers = (router, activity_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/changes")
async def list_changes(agg: _Agg, limit: int = 100) -> dict[str, Any]:
    """Unreviewed changes by API keys, newest first, each with the field-by-field diff."""
    return await service.unreviewed_changes(agg, limit)


@activity_router.get("/feed")
async def activity_feed(
    agg: _Agg, limit: int = 50, offset: int = 0, days: int = 30
) -> dict[str, Any]:
    """Every logged change (who, what, when, diff, review state), newest first."""
    return await service.activity_feed(agg, limit=limit, offset=offset, days=days)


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
    """Accept every pending change at once (people only; agent keys are refused)."""
    require_scope("write")
    return {"accepted": await service.accept_all(agg)}


__all__ = ["router"]
