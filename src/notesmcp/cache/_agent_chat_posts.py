"""Agent chat posts: writing a post's inbox rows, reading posts, and holding them for approval."""

from __future__ import annotations

import json
from collections.abc import Sequence

from notesmcp.cache._agent_chats import (
    _ROW_COLUMNS,
    AgentChatsMixin,
    Mentions,
    StoredChatMessage,
    StoredPost,
    _message,
    _post,
)
from notesmcp.cache._protocols import writes


class AgentChatPostsMixin(AgentChatsMixin):
    """Posts in chats, on top of the chats themselves."""

    async def insert_post(
        self,
        *,
        chat_id: str,
        post_id: str,
        message_ids: Sequence[str],
        to_prefixes: Sequence[str],
        from_prefix: str,
        body: str,
        reply_to: str | None,
        mentions: Mentions,
        held: str | None,
        notice: bool,
        created_at: str,
        max_unacked: int,
        prune_acked_before: str,
    ) -> bool:
        """Write one inbox row per recipient, or nothing when any recipient's backlog is full."""
        if len(message_ids) != len(to_prefixes) or not message_ids:
            raise ValueError("one message id per recipient, at least one")
        raw_mentions = None if mentions is None else json.dumps(mentions)
        try:
            async with self.transaction():
                for message_id, to_prefix in zip(message_ids, to_prefixes, strict=True):
                    inserted = await self.insert_agent_message(
                        message_id=message_id,
                        from_prefix=from_prefix,
                        to_prefix=to_prefix,
                        reply_to=reply_to,
                        body=body,
                        created_at=created_at,
                        max_unacked=max_unacked,
                        prune_acked_before=prune_acked_before,
                    )
                    if not inserted:
                        raise _BacklogFull
                    await self._db.execute(
                        "INSERT INTO agent_message_chat "
                        "(message_id, chat_id, post_id, mentions, held, notice) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (message_id, chat_id, post_id, raw_mentions, held, int(notice)),
                    )
                await self._db.execute(
                    "UPDATE agent_chats SET last_activity_at = ? "
                    "WHERE id = ? AND last_activity_at < ?",
                    (created_at, chat_id, created_at),
                )
        except _BacklogFull:
            return False
        return True

    async def get_chat_message(self, message_id: str) -> StoredChatMessage | None:
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} FROM agent_messages m "
            "JOIN agent_message_chat c ON c.message_id = m.id WHERE m.id = ?",
            (message_id,),
        ) as cur:
            row = await cur.fetchone()
        return _message(row) if row is not None else None

    async def get_post(self, post_id: str) -> StoredPost | None:
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} FROM agent_messages m "
            "JOIN agent_message_chat c ON c.message_id = m.id WHERE c.post_id = ? ORDER BY m.id",
            (post_id,),
        ) as cur:
            rows = [_message(r) async for r in cur]
        return _post(rows) if rows else None

    async def list_chat_posts(
        self, chat_id: str, *, before: str | None, limit: int
    ) -> list[StoredPost]:
        """The chat's newest ``limit`` posts before the ``before`` post id, oldest first."""
        sql = "SELECT DISTINCT post_id FROM agent_message_chat WHERE chat_id = ?"
        params: list[object] = [chat_id]
        if before is not None:
            sql += " AND post_id < ?"
            params.append(before)
        params.append(limit)
        async with self._db.query(sql + " ORDER BY post_id DESC LIMIT ?", params) as cur:
            post_ids = [str(r["post_id"]) async for r in cur]
        if not post_ids:
            return []
        marks = ", ".join("?" for _ in post_ids)
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} FROM agent_messages m "
            "JOIN agent_message_chat c ON c.message_id = m.id "
            f"WHERE c.post_id IN ({marks}) ORDER BY c.post_id, m.id",
            post_ids,
        ) as cur:
            rows = [_message(r) async for r in cur]
        grouped: dict[str, list[StoredChatMessage]] = {}
        for row in rows:
            grouped.setdefault(row.post_id, []).append(row)
        return [_post(grouped[p]) for p in sorted(grouped)]

    async def get_last_posts_by_member(self, chat_id: str) -> dict[str, str]:
        """Each sender's newest post id in the chat (held and declined posts left out)."""
        async with self._db.query(
            "SELECT m.from_prefix, MAX(c.post_id) AS last_post FROM agent_messages m "
            "JOIN agent_message_chat c ON c.message_id = m.id "
            "WHERE c.chat_id = ? AND c.held IS NULL GROUP BY m.from_prefix",
            (chat_id,),
        ) as cur:
            return {str(r["from_prefix"]): str(r["last_post"]) async for r in cur}

    async def list_held(self, chat_id: str | None) -> list[StoredChatMessage]:
        """Rows waiting for the owner's approval, oldest first (one chat or all)."""
        sql = (
            f"SELECT {_ROW_COLUMNS} FROM agent_messages m "
            "JOIN agent_message_chat c ON c.message_id = m.id WHERE c.held = 'approval'"
        )
        params: list[object] = []
        if chat_id is not None:
            sql += " AND c.chat_id = ?"
            params.append(chat_id)
        async with self._db.query(sql + " ORDER BY m.id", params) as cur:
            return [_message(r) async for r in cur]

    async def count_held(self) -> int:
        async with self._db.query(
            "SELECT COUNT(*) AS n FROM agent_message_chat WHERE held = 'approval'"
        ) as cur:
            row = await cur.fetchone()
        return int(row["n"]) if row is not None else 0

    @writes
    async def set_held(
        self,
        message_ids: Sequence[str],
        held: str | None,
        *,
        body: str | None = None,
        edited_by: str | None = None,
    ) -> None:
        """Release (``None``), hold or decline rows; an edit replaces their body."""
        if not message_ids:
            return
        marks = ", ".join("?" for _ in message_ids)
        await self._db.execute(
            f"UPDATE agent_message_chat SET held = ?, edited_by = COALESCE(?, edited_by) "
            f"WHERE message_id IN ({marks})",
            (held, edited_by, *message_ids),
        )
        if body is not None:
            await self._db.execute(
                f"UPDATE agent_messages SET body = ? WHERE id IN ({marks})", (body, *message_ids)
            )

    @writes
    async def update_unread_body(self, message_id: str, body: str) -> bool:
        """Replace a queued row's body; False once it was read or a turn took it."""
        changed = await self._db.execute(
            "UPDATE agent_messages SET body = ? WHERE id = ? AND acked_at IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM agent_turn_messages t WHERE t.message_id = ?)",
            (body, message_id, message_id),
        )
        return changed == 1

    @writes
    async def delete_unread_message(self, message_id: str) -> bool:
        """Remove a queued row; False once it was read or a turn took it."""
        changed = await self._db.execute(
            "DELETE FROM agent_messages WHERE id = ? AND acked_at IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM agent_turn_messages t WHERE t.message_id = ?)",
            (message_id, message_id),
        )
        return changed == 1


class _BacklogFull(Exception):
    """Rolls a post back when one recipient's unread backlog is full."""


__all__ = ["AgentChatPostsMixin"]
