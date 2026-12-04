"""Remote-only write-through operations: comments.

Assignee, status and labels are fields of ``update_item``. Comments target items that live on a
remote source (github, todoist, azure, notion) and are appended through the source provider; a
local item raises ReadOnlyError.
"""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.ids import as_item_id
from notesmcp.services.item_updates import parse_expected
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import OkResponse

router = APIRouter(prefix="/items", tags=["remote"])


@router.post(
    "/{item_id}/comments",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Append a comment to a remote item (github / todoist / azure / notion). "
        "Local items reject as read-only. Comments are append-only and not "
        "mirrored in the local cache. Pass idempotency_key so a retried call does not post "
        "the comment twice (same key with a different body is refused with 409). "
        "Pass expected_updated_at (the item's updated_at as you last read it) to refuse the write "
        "with a 409 conflict if the item changed since."
    ),
)
async def add_comment(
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
        idempotency_key=idempotency_key,
        expected_updated_at=parse_expected(expected_updated_at),
    )
    return OkResponse()


__all__ = ["router"]
