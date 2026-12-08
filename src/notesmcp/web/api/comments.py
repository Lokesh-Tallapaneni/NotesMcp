"""Comments on a synced item: read and posted through its provider.

Comments target items that live on a provider whose registry entry can take them; a local item
has none and posting to one raises ReadOnlyError.
"""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.core.ids import as_item_id
from notesmcp.services.item_updates import parse_expected
from notesmcp.services.pagination import clip_limit
from notesmcp.web.api._responses import answer_created, request_idempotency_key
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import CommentResponse, CommentsResponse

router = APIRouter(prefix="/items", tags=["comments"])

MAX_COMMENTS = 100  # every provider's comment read stops here
_DEFAULT_LIMIT = 50


async def _newest(agg: Agg, item_id: str, limit: int) -> CommentsResponse:
    size = clip_limit(limit, MAX_COMMENTS)
    found = await agg.comments(as_item_id(item_id), limit=size)
    view = await agg.get_item(as_item_id(item_id))
    return CommentsResponse(
        item_id=item_id,
        source=view.item.source,
        next_cursor=None,
        limit=size,
        items=[
            CommentResponse(author=c.author, body=c.body, created_at=c.created_at) for c in found
        ],
    )


@router.get(
    "/{item_id}/comments",
    expose_as_mcp_tool=True,
    summary="List comments",
    mcp_description=(
        "A synced item's newest comments from its provider (at most 100), oldest first. "
        "Local items have none (empty list)."
    ),
)
async def list_comments(
    agg: Agg,
    item_id: str,
    limit: int = _DEFAULT_LIMIT,
) -> CommentsResponse:
    """The newest ``limit`` comments of one item; providers give no older pages."""
    return await _newest(agg, item_id, limit)


@router.post(
    "/{item_id}/comments",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Create comment",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Comment on a synced provider item (local items: read_only; no edits); answers the stored "
        "comment. idempotency_key: a retry posts once and gets the first answer (other body: "
        "409). expected_updated_at: 409 if the item changed since you read it."
    ),
)
async def create_comment(
    request: Request,
    svc: Agg,
    item_id: str,
    body: Annotated[str, Body(embed=True)],
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> CommentResponse:
    """Add a comment to the remote item; a repeated ``idempotency_key`` posts nothing new."""
    posted = await svc.add_comment(
        as_item_id(item_id),
        body,
        idempotency_key=request_idempotency_key(request, idempotency_key),
        expected_updated_at=parse_expected(expected_updated_at),
    )
    answer_created()
    return CommentResponse(author=posted.author, body=posted.body, created_at=posted.created_at)


__all__ = ["router"]
