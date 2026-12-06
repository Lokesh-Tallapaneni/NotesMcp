"""Review queue: changes made through API keys that nobody has accepted or reverted yet."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import inbox as service
from notesmcp.web.deps import get_aggregator, needs_scope
from notesmcp.web.schemas import (
    AcceptedResponse,
    ActivityFeedResponse,
    InboxChangesResponse,
    OkResponse,
)

router = APIRouter(prefix="/inbox", tags=["inbox"])
activity_router = APIRouter(prefix="/activity", tags=["inbox"])
routers = (router, activity_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/changes")
async def list_changes(
    agg: _Agg, limit: int = 100, cursor: str | None = None
) -> InboxChangesResponse:
    """Unreviewed changes by API keys, newest first, each with the field-by-field diff."""
    return InboxChangesResponse(**await service.unreviewed_changes(agg, limit, cursor))


@activity_router.get("/feed")
async def activity_feed(
    agg: _Agg, limit: int = 50, cursor: str | None = None, days: int = 30
) -> ActivityFeedResponse:
    """Every logged change (who, what, when, diff, review state), newest first."""
    return ActivityFeedResponse(
        **await service.activity_feed(agg, limit=limit, cursor=cursor, days=days)
    )


@router.post("/changes/{change_id}/accept")
async def accept_change(agg: _Agg, change_id: int) -> OkResponse:
    await agg.accept_change(change_id)
    return OkResponse()


@router.post("/changes/{change_id}/revert")
async def revert_change(agg: _Agg, change_id: int) -> OkResponse:
    """Restore the values the change replaced (refused if the item changed again since)."""
    await agg.revert_change(change_id)
    return OkResponse()


@router.post("/changes/accept-all", dependencies=[needs_scope("write")])
async def accept_all(agg: _Agg) -> AcceptedResponse:
    """Accept every pending change at once (people only; agent keys are refused)."""
    return AcceptedResponse(accepted=await service.accept_all(agg))


__all__ = ["router"]
