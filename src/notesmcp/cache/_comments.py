"""Comments this server keeps, on local items and records; a synced item's live at its source."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import fenced_items_sql, fenced_records_sql
from notesmcp.core.ulid import new_ulid

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
    from notesmcp.storage.contract import Database
else:
    CacheHost = object

CommentTarget = Literal["item", "record"]

_COLUMNS = (
    "id, target_kind, target_id, author_prefix, author_label, author_kind, body, created_at, "
    "updated_at, edited, deleted_at"
)


@dataclass(frozen=True, slots=True)
class StoredComment:
    """One kept comment; ``deleted_at`` is set while a delete can still be undone."""

    id: str
    target_kind: str
    target_id: str
    author_prefix: str
    author_label: str
    author_kind: str
    body: str
    created_at: str
    updated_at: str
    edited: bool
    deleted_at: str | None


def _comment(row: Any) -> StoredComment:
    return StoredComment(
        id=str(row["id"]),
        target_kind=str(row["target_kind"]),
        target_id=str(row["target_id"]),
        author_prefix=str(row["author_prefix"]),
        author_label=str(row["author_label"]),
        author_kind=str(row["author_kind"]),
        body=str(row["body"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        edited=bool(row["edited"]),
        deleted_at=str(row["deleted_at"]) if row["deleted_at"] else None,
    )


class CommentsMixin(CacheHost):
    """Add, list, edit, delete and restore kept comments, with the people each one mentions."""

    @writes
    async def add_kept_comment(
        self,
        target_kind: CommentTarget,
        target_id: str,
        *,
        author: tuple[str, str, str],
        body: str,
        at: str,
        mentions: Collection[str],
    ) -> StoredComment:
        """Store a comment by ``author`` (key prefix, label, kind) and index whom it mentions.

        Its time is always later than the thread's other comments, even within one clock tick:
        the change log names the comment it is about by that time.
        """
        db = self._db
        async with db.query(
            "SELECT MAX(created_at) FROM comments WHERE target_kind = ? AND target_id = ?",
            (target_kind, target_id),
        ) as cur:
            row = await cur.fetchone()
        if row is not None and row[0] is not None:
            after = datetime.fromisoformat(str(row[0])) + timedelta(microseconds=1)
            at = max(datetime.fromisoformat(at), after).isoformat()
        comment_id = new_ulid()
        prefix, label, kind = author
        await db.execute(
            f"INSERT INTO comments ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL)",
            (comment_id, target_kind, target_id, prefix, label, kind, body, at, at),
        )
        await _index_mentions(db, comment_id, target_kind, target_id, mentions)
        return StoredComment(
            comment_id, target_kind, target_id, prefix, label, kind, body, at, at, False, None
        )

    def _fenced_targets_sql(self) -> tuple[str, list[Any]]:
        """`` AND ...`` keeping to comments on an item or record inside the fence."""
        items, item_params = fenced_items_sql(self._fence, "target_id")
        if not items:
            return "", []
        records, record_params = fenced_records_sql(self._fence, "target_id")
        clause = f" AND ((target_kind = 'item'{items}) OR (target_kind = 'record'{records}))"
        return clause, [*item_params, *record_params]

    async def list_kept_comments(
        self,
        target_kind: CommentTarget,
        target_id: str,
        *,
        limit: int,
        before: tuple[str, str] | None = None,
    ) -> list[StoredComment]:
        """The newest ``limit`` comments that are not deleted, newest first; with ``before``
        (a ``(created_at, id)``) only those older than it."""
        db = self._db
        fence, fence_params = self._fenced_targets_sql()
        older, older_params = "", []
        if before is not None:
            older = " AND (created_at < ? OR (created_at = ? AND id < ?))"
            older_params = [before[0], before[0], before[1]]
        async with db.query(
            f"SELECT {_COLUMNS} FROM comments WHERE target_kind = ? AND target_id = ? "
            f"AND deleted_at IS NULL{older}{fence} ORDER BY created_at DESC, id DESC LIMIT ?",
            (target_kind, target_id, *older_params, *fence_params, limit),
        ) as cur:
            return [_comment(r) async for r in cur]

    async def count_kept_comments(self, target_kind: CommentTarget, target_id: str) -> int:
        """How many comments of one thread are not deleted."""
        db = self._db
        fence, fence_params = self._fenced_targets_sql()
        async with db.query(
            "SELECT COUNT(*) FROM comments WHERE target_kind = ? AND target_id = ? "
            f"AND deleted_at IS NULL{fence}",
            (target_kind, target_id, *fence_params),
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row is not None else 0

    async def get_kept_comment(self, comment_id: str) -> StoredComment | None:
        """A comment by id, deleted or not."""
        db = self._db
        fence, fence_params = self._fenced_targets_sql()
        async with db.query(
            f"SELECT {_COLUMNS} FROM comments WHERE id = ?{fence}", (comment_id, *fence_params)
        ) as cur:
            row = await cur.fetchone()
        return _comment(row) if row is not None else None

    @writes
    async def update_kept_comment(
        self, comment: StoredComment, body: str, *, at: str, mentions: Collection[str]
    ) -> None:
        """Replace a comment's body, mark it edited and index whom it now mentions."""
        db = self._db
        await db.execute(
            "UPDATE comments SET body = ?, updated_at = ?, edited = 1 WHERE id = ?",
            (body, at, comment.id),
        )
        await db.execute("DELETE FROM comment_mentions WHERE comment_id = ?", (comment.id,))
        await _index_mentions(db, comment.id, comment.target_kind, comment.target_id, mentions)

    @writes
    async def set_kept_comment_deleted(self, comment_id: str, deleted_at: str | None) -> None:
        """Delete (a time) or restore (None) a comment; mention search skips a deleted one."""
        db = self._db
        await db.execute(
            "UPDATE comments SET deleted_at = ? WHERE id = ?", (deleted_at, comment_id)
        )

    async def list_all_kept_comments(self, *, after: str, limit: int) -> list[StoredComment]:
        """Every comment that is not deleted, by id after ``after``: one page of the export."""
        db = self._db
        async with db.query(
            f"SELECT {_COLUMNS} FROM comments WHERE deleted_at IS NULL AND id > ? "
            "ORDER BY id LIMIT ?",
            (after, limit),
        ) as cur:
            return [_comment(r) async for r in cur]


async def _index_mentions(
    db: Database,
    comment_id: str,
    target_kind: str,
    target_id: str,
    person_ids: Collection[str],
) -> None:
    """Index whom a comment mentions; the caller holds the write block."""
    await db.executemany(
        "INSERT INTO comment_mentions (comment_id, target_kind, target_id, person_id) "
        "VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
        [(comment_id, target_kind, target_id, pid) for pid in sorted(person_ids)],
    )


__all__ = ["CommentTarget", "CommentsMixin", "StoredComment"]
