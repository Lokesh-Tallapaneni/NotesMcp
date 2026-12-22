"""Comments: a synced item's are read from and posted to its provider; a local item's and a
record's are kept by this server, where their author can edit or delete them."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services import comments
from notesmcp.services.item_updates import parse_expected
from notesmcp.services.pagination import clip_limit
from notesmcp.web.api._responses import answer_created, create_once, request_idempotency_key
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import CommentResponse, CommentsResponse, RecordCommentsResponse

router = APIRouter(prefix="/items", tags=["comments"])
record_router = APIRouter(prefix="/records", tags=["comments"])
comment_router = APIRouter(prefix="/comments", tags=["comments"])
routers = (comment_router, router, record_router)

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


@comment_router.post(
    "",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Write comment",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Comment on an item (item_id; a synced one posts to its provider, a local one is kept "
        "here) or a record (record_id): exactly one of them. @[Name](person:id) mentions "
        "someone. idempotency_key: a retry posts once (other body: 409); "
        "expected_updated_at: 409 if the item or record changed. With comment_id it edits "
        "that comment on item_id instead (one kept here; its author or the owner only)."
    ),
)
async def write_comment(
    request: Request,
    agg: Agg,
    body: Annotated[str, Body(embed=True)],
    item_id: Annotated[str | None, Body(None, embed=True)] = None,
    record_id: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
    comment_id: Annotated[str | None, Body(None, embed=True)] = None,
) -> CommentResponse:
    """Add a comment to an item or a record, or with ``comment_id`` edit one on an item."""
    if comment_id is not None:
        return await _edit(
            agg, item_id, comment_id, body, record_id, idempotency_key, expected_updated_at
        )
    if (item_id is None) == (record_id is None):
        raise ValidationError(field="item_id", reason="send exactly one of item_id and record_id")
    key = request_idempotency_key(request, idempotency_key)
    expected = parse_expected(expected_updated_at)
    if record_id is None:
        assert item_id is not None  # exactly one, checked above
        posted = await comments.add_item_comment(
            agg, item_id, body, idempotency_key=key, expected_updated_at=expected
        )
        answer_created()
        return _response(posted)
    on_record = record_id

    async def post() -> CommentResponse:
        return _response(
            await comments.add_record_comment(agg, on_record, body, expected_updated_at=expected)
        )

    made = await create_once(
        agg,
        CommentResponse,
        kind="record_comment",
        key=key,
        fields={"record_id": on_record, "body": body},
        create=post,
        id_of=lambda c: c.id or on_record,
    )
    answer_created()
    return made


async def _edit(
    agg: AggregatorService,
    item_id: str | None,
    comment_id: str,
    body: str,
    *only_new: str | None,
) -> CommentResponse:
    """An edit names its item; record_id, idempotency_key and expected_updated_at are a new
    comment's alone, so one sent with comment_id is refused rather than ignored."""
    for name, value in zip(
        ("record_id", "idempotency_key", "expected_updated_at"), only_new, strict=True
    ):
        if value is not None:
            raise ValidationError(field=name, reason="not taken with comment_id")
    if item_id is None:
        raise ValidationError(field="item_id", reason="an edit names the item of the comment")
    return _response(await comments.edit_comment(agg, "item", item_id, comment_id, body))


# HTTP only, for the web and Android: agents edit with write_comment(comment_id=...).
@router.patch("/{item_id}/comments/{comment_id}", dependencies=[needs_scope("write")])
async def update_comment(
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


@record_router.patch("/{record_id}/comments/{comment_id}", dependencies=[needs_scope("write")])
async def update_record_comment(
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
