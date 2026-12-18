"""Comments: a synced item's are read from and posted to its provider; a local item's and a
record's are kept by this server, where their author can edit or delete them."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.services import comments
from notesmcp.services.item_updates import parse_expected
from notesmcp.services.pagination import clip_limit
from notesmcp.web.api._responses import answer_created, create_once, request_idempotency_key
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import CommentResponse, CommentsResponse, RecordCommentsResponse

router = APIRouter(prefix="/items", tags=["comments"])
record_router = APIRouter(prefix="/records", tags=["comments"])
routers = (router, record_router)

MAX_COMMENTS = comments.MAX_COMMENTS
_DEFAULT_LIMIT = 50


def _response(view: comments.CommentView) -> CommentResponse:
    return CommentResponse(
        id=view.id,
        author=view.author,
        author_kind=view.author_kind,
        body=view.body,
        created_at=view.created_at,
        edited=view.edited,
        editable=view.editable,
    )


@router.get(
    "/{item_id}/comments",
    expose_as_mcp_tool=True,
    summary="List comments",
    mcp_description=(
        "An item's newest comments, oldest first; pass next_cursor as cursor for older ones "
        "(a synced item's thread is its newest 100)."
    ),
)
async def list_comments(
    agg: Agg, item_id: str, limit: int = _DEFAULT_LIMIT, cursor: str | None = None
) -> CommentsResponse:
    """One page of an item's comments, oldest first; ``next_cursor`` leads to older ones."""
    size = clip_limit(limit, MAX_COMMENTS)
    source, page = await comments.list_item_comments(agg, item_id, size, cursor)
    return CommentsResponse(
        item_id=item_id,
        source=source,
        kept=comments.is_kept(source),
        next_cursor=page.next_cursor,
        limit=size,
        total=page.total,
        items=[_response(c) for c in page.comments],
    )


@router.post(
    "/{item_id}/comments",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Create comment",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Comment on an item (a synced one posts to its provider, a local one is kept here). "
        "idempotency_key: a retry posts once (other body: 409); expected_updated_at: 409 if "
        "the item changed."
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
    """Add a comment; a repeated ``idempotency_key`` posts nothing new."""
    posted = await comments.add_item_comment(
        svc,
        item_id,
        body,
        idempotency_key=request_idempotency_key(request, idempotency_key),
        expected_updated_at=parse_expected(expected_updated_at),
    )
    answer_created()
    return _response(posted)


@router.patch(
    "/{item_id}/comments/{comment_id}",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Edit comment",
    mcp_description="Edit a kept comment (its author or the owner only).",
)
async def edit_comment(
    agg: Agg, item_id: str, comment_id: str, body: Annotated[str, Body(embed=True)]
) -> CommentResponse:
    return _response(await comments.edit_comment(agg, "item", item_id, comment_id, body))


@router.delete(
    "/{item_id}/comments/{comment_id}", dependencies=[needs_scope("write")], status_code=204
)
async def delete_comment(agg: Agg, item_id: str, comment_id: str) -> None:
    """Delete a local item's comment; restore brings it back."""
    await comments.delete_comment(agg, "item", item_id, comment_id)


@router.post("/{item_id}/comments/{comment_id}/restore", dependencies=[needs_scope("write")])
async def restore_comment(agg: Agg, item_id: str, comment_id: str) -> CommentResponse:
    """Undo deleting a local item's comment."""
    return _response(await comments.restore_comment(agg, "item", item_id, comment_id))


@record_router.get("/{record_id}/comments")
async def list_record_comments(
    agg: Agg, record_id: str, limit: int = _DEFAULT_LIMIT, cursor: str | None = None
) -> RecordCommentsResponse:
    """One page of a record's comments, oldest first; ``next_cursor`` leads to older ones."""
    size = clip_limit(limit, MAX_COMMENTS)
    page = await comments.list_record_comments(agg, record_id, size, cursor)
    return RecordCommentsResponse(
        record_id=record_id,
        next_cursor=page.next_cursor,
        limit=size,
        total=page.total,
        items=[_response(c) for c in page.comments],
    )


@record_router.post(
    "/{record_id}/comments",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Comment on record",
    mcp_description=(
        "Comment on a record; @[Name](person:id) mentions someone. idempotency_key: a retry "
        "posts once; expected_updated_at: 409 if the record changed."
    ),
)
async def comment_record(
    request: Request,
    agg: Agg,
    record_id: str,
    body: Annotated[str, Body(embed=True)],
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> CommentResponse:
    """Keep a comment on a record; a repeated ``idempotency_key`` posts nothing new."""
    expected = parse_expected(expected_updated_at)

    async def post() -> CommentResponse:
        posted = await comments.add_record_comment(
            agg, record_id, body, expected_updated_at=expected
        )
        return _response(posted)

    made = await create_once(
        agg,
        CommentResponse,
        kind="record_comment",
        key=request_idempotency_key(request, idempotency_key),
        fields={"record_id": record_id, "body": body},
        create=post,
        id_of=lambda c: c.id or record_id,
    )
    answer_created()
    return made


@record_router.patch("/{record_id}/comments/{comment_id}", dependencies=[needs_scope("write")])
async def edit_record_comment(
    agg: Agg, record_id: str, comment_id: str, body: Annotated[str, Body(embed=True)]
) -> CommentResponse:
    """Change a record's comment (its author's key or the owner only)."""
    return _response(await comments.edit_comment(agg, "record", record_id, comment_id, body))


@record_router.delete(
    "/{record_id}/comments/{comment_id}", dependencies=[needs_scope("write")], status_code=204
)
async def delete_record_comment(agg: Agg, record_id: str, comment_id: str) -> None:
    """Delete a record's comment; restore brings it back."""
    await comments.delete_comment(agg, "record", record_id, comment_id)


@record_router.post(
    "/{record_id}/comments/{comment_id}/restore", dependencies=[needs_scope("write")]
)
async def restore_record_comment(agg: Agg, record_id: str, comment_id: str) -> CommentResponse:
    """Undo deleting a record's comment."""
    return _response(await comments.restore_comment(agg, "record", record_id, comment_id))


__all__ = ["record_router", "router", "routers"]
