"""Review queue: changes made through API keys that nobody has accepted or reverted yet."""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.services import inbox as service
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import (
    AcceptedResponse,
    ActivityFeedResponse,
    InboxChangesResponse,
    ReviewedChangeResponse,
)

router = APIRouter(prefix="/inbox", tags=["inbox"])
activity_router = APIRouter(prefix="/activity", tags=["inbox"])
routers = (router, activity_router)


@router.get("/changes")
async def list_changes(
    agg: Agg, limit: int = 100, cursor: str | None = None
) -> InboxChangesResponse:
    """Unreviewed changes by API keys, newest first, each with the field-by-field diff."""
    return InboxChangesResponse.model_validate(await service.unreviewed_changes(agg, limit, cursor))


@activity_router.get("/feed")
async def activity_feed(
    agg: Agg, limit: int = 50, cursor: str | None = None, days: int = 30
) -> ActivityFeedResponse:
    """Every logged change (who, what, when, diff, review state), newest first."""
    return ActivityFeedResponse.model_validate(
        await service.activity_feed(agg, limit=limit, cursor=cursor, days=days)
    )


@router.post("/changes/{change_id}/accept", dependencies=[needs_scope("write")])
async def accept_change(agg: Agg, change_id: int) -> ReviewedChangeResponse:
    """Keep an agent's change; answers the change as it now stands."""
    return ReviewedChangeResponse.model_validate(await service.accept_change(agg, change_id))


@router.post("/changes/{change_id}/revert", dependencies=[needs_scope("write")])
async def revert_change(agg: Agg, change_id: int) -> ReviewedChangeResponse:
    """Restore the values the change replaced (refused if the item changed again since)."""
    return ReviewedChangeResponse.model_validate(await service.revert_change(agg, change_id))


@router.post("/changes/{change_id}/restore", dependencies=[needs_scope("write")])
async def restore_change(agg: Agg, change_id: int) -> ReviewedChangeResponse:
    """Put back a change that was undone (refused if the item changed again since); it waits
    in Review again."""
    return ReviewedChangeResponse.model_validate(await service.restore_change(agg, change_id))


@router.post("/changes/accept-all", dependencies=[needs_scope("write")])
async def accept_all(agg: Agg) -> AcceptedResponse:
    """Accept every pending change at once (people only; agent keys are refused)."""
    return AcceptedResponse(accepted=await service.accept_all(agg))


__all__ = ["router"]
