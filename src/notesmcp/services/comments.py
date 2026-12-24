"""Comments: a synced item's live at its provider; a local item's and a record's are kept here.

A kept comment can be edited or deleted by its author's key, or by the owner (an admin key); a
deleted one stays stored, so Undo can bring it back.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.provider_writes import comment_author
from notesmcp.aggregator.write_gate import check_expected
from notesmcp.cache import CommentTarget, StoredComment
from notesmcp.core.errors import NotCommentAuthorError, NotFoundError, ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.core.mentions import mentioned_ids
from notesmcp.core.models import is_local, validate_kept_comment_body
from notesmcp.providers.contract import Comment
from notesmcp.security import scope
from notesmcp.services._shared import require_item
from notesmcp.services.pagination import item_cursor, query_fingerprint, read_item_cursor

MAX_COMMENTS = 100  # a provider's read stops here, and a kept thread's page holds as many


@dataclass(frozen=True, slots=True)
class CommentView:
    """One comment as callers see it; ``id`` is None for a provider's, which is not kept here."""

    id: str | None
    author: str
    author_kind: str
    body: str
    created_at: str
    edited: bool = False
    editable: bool = False


@dataclass(frozen=True, slots=True)
class CommentPage:
    """One page of a thread, oldest first; ``next_cursor`` leads to older comments.

    A kept thread pages to its first comment and has a ``total``; a provider's is read once, its
    newest ``limit`` comments, since a provider's thread has no cursor to resume from.
    """

    comments: list[CommentView]
    limit: int
    next_cursor: str | None = None
    total: int | None = None


async def _kept_page(
    agg: AggregatorService, kind: CommentTarget, target_id: str, limit: int, cursor: str | None
) -> CommentPage:
    query = query_fingerprint("comments", kind, target_id)
    before = read_item_cursor(cursor, query)
    found = await agg.cache.list_kept_comments(kind, target_id, limit=limit + 1, before=before)
    window = found[:limit]
    oldest = window[-1] if len(found) > limit else None
    return CommentPage(
        comments=[comment_view(c) for c in reversed(window)],
        limit=limit,
        next_cursor=None if oldest is None else item_cursor(oldest.created_at, oldest.id, query),
        total=await agg.cache.count_kept_comments(kind, target_id),
    )


def _now(agg: AggregatorService) -> str:
    return agg.local_day.clock().astimezone(UTC).isoformat()


def _may_change(comment: StoredComment) -> bool:
    """Its author, or the owner: no key, or a person's admin key. An agent's admin key manages
    agents, never other people's comments."""
    actor = scope.current_actor()
    if actor is None or actor.prefix == comment.author_prefix:
        return True
    return actor.scope == "admin" and not scope.is_agent(actor)


def is_kept(source: str) -> bool:
    """Whether this server keeps an item's comments (a local item's) rather than its provider."""
    return is_local(source)


def comment_view(comment: Comment | StoredComment) -> CommentView:
    if isinstance(comment, StoredComment):
        return CommentView(
            id=comment.id,
            author=comment.author_label,
            author_kind=comment.author_kind,
            body=comment.body,
            created_at=comment.created_at,
            edited=comment.edited,
            editable=_may_change(comment),
        )
    return CommentView(None, comment.author, "source", comment.body, comment.created_at)


async def _record_row(
    agg: AggregatorService, record_id: str, access: Literal["read", "write"] = "read"
) -> dict[str, Any]:
    missing = f"record not found: {record_id}"
    record = await agg.cache.records.get_record(record_id)
    if record is None:
        raise NotFoundError(missing)
    scope.require_project(record["project_id"], access, missing=missing)
    return record


async def list_item_comments(
    agg: AggregatorService, item_id: str, limit: int, cursor: str | None = None
) -> tuple[str, CommentPage]:
    """The item's source and a page of its comments (kept here when the item is local)."""
    row = await require_item(agg, item_id)
    source = str(row["source"])
    if is_local(source):
        return source, await _kept_page(agg, "item", item_id, limit, cursor)
    if cursor is not None:
        raise ValidationError(
            field="cursor", reason="a synced item's comments are read in one page from its source"
        )
    found = await agg.comments(as_item_id(item_id), limit=limit)
    return source, CommentPage(comments=[comment_view(c) for c in found], limit=limit)


async def add_item_comment(
    agg: AggregatorService,
    item_id: str,
    body: str,
    *,
    idempotency_key: str | None,
    expected_updated_at: datetime | None,
) -> CommentView:
    """Post to a synced item's provider, or keep the comment here for a local item."""
    posted = await agg.add_comment(
        as_item_id(item_id),
        body,
        idempotency_key=idempotency_key,
        expected_updated_at=expected_updated_at,
    )
    return comment_view(posted)


async def list_record_comments(
    agg: AggregatorService, record_id: str, limit: int, cursor: str | None = None
) -> CommentPage:
    """A page of a record's comments, oldest first."""
    await _record_row(agg, record_id)
    return await _kept_page(agg, "record", record_id, limit, cursor)


async def add_record_comment(
    agg: AggregatorService,
    record_id: str,
    body: str,
    *,
    expected_updated_at: datetime | None = None,
) -> CommentView:
    """Keep a comment on a record; it mentions people as an item's comment does.

    ``expected_updated_at`` refuses it with a stale-write 409 when the record changed since.
    """
    text = validate_kept_comment_body(body)
    check_expected(await _record_row(agg, record_id, "write"), expected_updated_at, "record")
    kept = await agg.cache.add_kept_comment(
        "record",
        record_id,
        author=comment_author(scope.current_actor()),
        body=text,
        at=_now(agg),
        mentions=mentioned_ids(text),
    )
    return comment_view(kept)


async def _own_comment(
    agg: AggregatorService, target: CommentTarget, target_id: str, comment_id: str, *, deleted: bool
) -> StoredComment:
    """The kept comment of this target that the caller may change; ``deleted`` picks which state."""
    if target == "item":
        await require_item(agg, target_id, "write")
    else:
        await _record_row(agg, target_id, "write")
    found = await agg.cache.get_kept_comment(comment_id)
    if (
        found is None
        or found.target_kind != target
        or found.target_id != target_id
        or (found.deleted_at is not None) != deleted
    ):
        raise NotFoundError(f"comment not found: {comment_id}")
    if not _may_change(found):
        raise NotCommentAuthorError(
            "only the comment's author, or the owner, can change or delete it"
        )
    return found


async def edit_comment(
    agg: AggregatorService, target: CommentTarget, target_id: str, comment_id: str, body: str
) -> CommentView:
    text = validate_kept_comment_body(body)
    found = await _own_comment(agg, target, target_id, comment_id, deleted=False)
    if text != found.body:
        await agg.cache.update_kept_comment(found, text, at=_now(agg), mentions=mentioned_ids(text))
    return comment_view(await _stored(agg, comment_id))


async def delete_comment(
    agg: AggregatorService, target: CommentTarget, target_id: str, comment_id: str
) -> CommentView:
    """Delete a kept comment and answer it as it was; it can be restored until its target is
    purged."""
    found = await _own_comment(agg, target, target_id, comment_id, deleted=False)
    await agg.cache.set_kept_comment_deleted(comment_id, _now(agg))
    return comment_view(found)


async def restore_comment(
    agg: AggregatorService, target: CommentTarget, target_id: str, comment_id: str
) -> CommentView:
    """Undo a delete: the comment comes back as it was."""
    await _own_comment(agg, target, target_id, comment_id, deleted=True)
    await agg.cache.set_kept_comment_deleted(comment_id, None)
    return comment_view(await _stored(agg, comment_id))


async def _stored(agg: AggregatorService, comment_id: str) -> StoredComment:
    found = await agg.cache.get_kept_comment(comment_id)
    if found is None:
        raise NotFoundError(f"comment not found: {comment_id}")
    return found


__all__ = [
    "MAX_COMMENTS",
    "CommentPage",
    "CommentView",
    "add_item_comment",
    "add_record_comment",
    "comment_view",
    "delete_comment",
    "edit_comment",
    "is_kept",
    "list_item_comments",
    "list_record_comments",
    "restore_comment",
]
