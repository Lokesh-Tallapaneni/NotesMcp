"""Remote-only write-through operations: comments.

Assignee, status and labels are fields of ``update_item``. Comments target items that live on a
remote source (github, todoist, azure, notion) and are appended through the source provider; a
local item raises ReadOnlyError.
"""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.ids import as_item_id
from notesmcp.services.item_updates import parse_expected
from notesmcp.web.api._responses import answer_created, request_idempotency_key
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import OkResponse

router = APIRouter(prefix="/items", tags=["remote"])


@router.post(
    "/{item_id}/comments",
    expose_as_mcp_tool=True,
    summary="Create comment",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Post a comment on a synced provider item (local items are read_only; comments cannot "
        "be edited). idempotency_key stops a retry posting twice (same key, other body: 409); "
        "expected_updated_at makes it a 409 if the item changed since you read it."
    ),
)
async def create_comment(
    request: Request,
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    body: Annotated[str, Body(embed=True)],
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> OkResponse:
    """Add a comment to the remote item; a repeated ``idempotency_key`` posts nothing new."""
    await svc.add_comment(
        as_item_id(item_id),
        body,
        idempotency_key=request_idempotency_key(request, idempotency_key),
        expected_updated_at=parse_expected(expected_updated_at),
    )
    answer_created()
    return OkResponse()


__all__ = ["router"]
