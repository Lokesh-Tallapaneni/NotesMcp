"""The change log: one list for activity, the review queue and an item's history, and its
review (accept, revert, restore)."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body

from notesmcp.services import inbox as service
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import AcceptedResponse, ChangesResponse, ReviewedChangeResponse

router = APIRouter(prefix="/changes", tags=["changes"])


@router.get(
    "",
    expose_as_mcp_tool=True,
    summary="List activity",
    mcp_description=(
        "The change log, newest first, with diffs and review state. Filters: item_id, "
        "review=pending, days, who=agents|people, op, kind=created|edited|moved|completed|"
        "linked|deleted|refused; cursor=next_cursor."
    ),
)
async def list_activity(
    agg: Agg,
    limit: int = 50,
    cursor: str | None = None,
    item_id: str | None = None,
    review: str | None = None,
    days: int | None = None,
    who: str | None = None,
    op: str | None = None,
    kind: str | None = None,
) -> ChangesResponse:
    """The change log newest first; changes made or reviewed between pages never repeat."""
    return ChangesResponse.model_validate(
        await service.list_changes(
            agg,
            limit=limit,
            cursor=cursor,
            item_id=item_id,
            review=review,
            days=days,
            who=who,
            op=op,
            kind=kind,
        )
    )


@router.post("/{change_id}/accept", dependencies=[needs_scope("write")])
async def accept_change(agg: Agg, change_id: int) -> ReviewedChangeResponse:
    """Keep an agent's change; answers the change as it now stands."""
    return ReviewedChangeResponse.model_validate(await service.accept_change(agg, change_id))


@router.post("/{change_id}/revert", dependencies=[needs_scope("write")])
async def revert_change(agg: Agg, change_id: int) -> ReviewedChangeResponse:
    """Restore the values the change replaced (refused if the item changed again since)."""
    return ReviewedChangeResponse.model_validate(await service.revert_change(agg, change_id))


@router.post("/{change_id}/restore", dependencies=[needs_scope("write")])
async def restore_change(agg: Agg, change_id: int) -> ReviewedChangeResponse:
    """Take back a review, so the change waits in Review again: a kept one as it is, an undone
    one applied again (refused if the item changed again since)."""
    return ReviewedChangeResponse.model_validate(await service.restore_change(agg, change_id))


@router.post("/accept-all", dependencies=[needs_scope("write")])
async def accept_all(
    agg: Agg, up_to_id: Annotated[int | None, Body(None, embed=True)] = None
) -> AcceptedResponse:
    """Accept every pending change at once (people only; agent keys are refused).

    up_to_id: the newest change the person saw; changes made after it stay for review.
    """
    return AcceptedResponse(accepted=await service.accept_all(agg, up_to_id=up_to_id))


__all__ = ["router"]
