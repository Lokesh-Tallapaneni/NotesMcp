"""Agent chat posts: writing a post's inbox rows, reading posts, and holding them for approval."""

from __future__ import annotations

import json
from collections.abc import Sequence

from notesmcp.cache._agent_chat_rows import (
    _ROW_COLUMNS,
    _ROW_FROM,
    NOT_A_RUN,
    POST_SEQ_OF,
    Mentions,
    StoredChatMessage,
    StoredPost,
    _message,
    _post,
)
from notesmcp.cache._agent_chats import AgentChatsMixin
from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks, contains_pattern, fold_function


class AgentChatPostsMixin(AgentChatsMixin):
    """Posts in chats, on top of the chats themselves."""

    @writes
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
        hop: int = 0,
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
                    )
                    if not inserted:
                        raise _BacklogFull
                    await self._db.execute(
                        "INSERT INTO agent_message_chat "
                        "(message_id, chat_id, post_id, mentions, held, notice) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (message_id, chat_id, post_id, raw_mentions, held, int(notice)),
                    )
                    if hop > 0:
                        await self._db.execute(
                            "INSERT INTO agent_message_hops (message_id, hop) VALUES (?, ?)",
                            (message_id, hop),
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
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} WHERE m.id = ?",
            (message_id,),
        ) as cur:
            row = await cur.fetchone()
        return _message(row) if row is not None else None

    async def list_posts_from(
        self, chat_id: str, from_prefix: str, *, since: str
    ) -> list[StoredPost]:
        """The posts ``from_prefix`` wrote in a chat from ``since`` on, oldest first."""
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} "
            "WHERE c.chat_id = ? AND m.from_prefix = ? AND m.created_at >= ? ORDER BY o.seq",
            (chat_id, from_prefix, since),
        ) as cur:
            rows = [_message(r) async for r in cur]
        posts: dict[str, list[StoredChatMessage]] = {}
        for row in rows:
            posts.setdefault(row.post_id, []).append(row)
        return [_post(p) for p in posts.values()]

    async def get_post(self, post_id: str) -> StoredPost | None:
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} WHERE c.post_id = ? ORDER BY o.seq",
            (post_id,),
        ) as cur:
            rows = [_message(r) async for r in cur]
        return _post(rows) if rows else None

    async def search_chat_posts(
        self,
        text: str,
        *,
        chat_id: str | None,
        limit: int,
        kinds: Sequence[str] = (),
        member: str | None = None,
        group_id: str | None = None,
        runs: bool | None = None,
    ) -> list[StoredPost]:
        """Posts whose text contains ``text`` (any case), newest first; notices are left out.

        ``kinds``, ``member`` and ``group_id`` narrow it to chats of those kinds, with that
        member, or of that group; ``runs`` to those an automation started (or the others). A plain
        scan: retention keeps the chat tables small, and a word
        inside a sentence needs a substring match, which no index serves.
        """
        sql = (
            "SELECT c.post_id, MIN(o.seq) AS first FROM agent_message_chat c "
            "JOIN agent_messages m ON m.id = c.message_id "
            "JOIN agent_message_order o ON o.message_id = c.message_id "
            f"WHERE c.notice = 0 AND {fold_function(text)}(m.body) LIKE ? ESCAPE '!'"
        )
        params: list[object] = [contains_pattern(text)]
        if chat_id is not None:
            sql += " AND c.chat_id = ?"
            params.append(chat_id)
        if kinds:
            marks = ", ".join("?" for _ in kinds)
            sql += f" AND c.chat_id IN (SELECT id FROM agent_chats WHERE kind IN ({marks}))"
            params.extend(kinds)
        if member is not None:
            sql += " AND c.chat_id IN (SELECT chat_id FROM agent_chat_members WHERE prefix = ?)"
            params.append(member)
        if group_id is not None:
            sql += " AND c.chat_id IN (SELECT chat_id FROM agent_chat_groups WHERE group_id = ?)"
            params.append(group_id)
        if runs is not None:
            sql += f" AND {'NOT ' if runs else ''}{NOT_A_RUN.format(chat='c.chat_id')}"
        params.append(limit)
        async with self._db.query(
            sql + " GROUP BY c.post_id ORDER BY first DESC LIMIT ?", params
        ) as cur:
            post_ids = [str(r["post_id"]) async for r in cur]
        posts = await self._posts_by_id(post_ids)
        return [posts[p] for p in post_ids if p in posts]

    async def _posts_by_id(self, post_ids: Sequence[str]) -> dict[str, StoredPost]:
        if not post_ids:
            return {}
        marks = ", ".join("?" for _ in post_ids)
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} WHERE c.post_id IN ({marks}) ORDER BY o.seq",
            list(post_ids),
        ) as cur:
            rows = [_message(r) async for r in cur]
        grouped: dict[str, list[StoredChatMessage]] = {}
        for row in rows:
            grouped.setdefault(row.post_id, []).append(row)
        return {post_id: _post(posted) for post_id, posted in grouped.items()}

    async def count_chat_posts(self, chat_id: str, *, before: str) -> int:
        """How many of the chat's posts were written before post ``before``."""
        async with self._db.query(
            "SELECT COUNT(*) AS n FROM (SELECT c.post_id FROM agent_message_chat c "
            "JOIN agent_message_order o ON o.message_id = c.message_id WHERE c.chat_id = ? "
            f"GROUP BY c.post_id HAVING MIN(o.seq) < {POST_SEQ_OF}) AS older",
            (chat_id, before),
        ) as cur:
            row = await cur.fetchone()
        return int(row["n"]) if row is not None else 0

    async def list_chat_posts(
        self, chat_id: str, *, before: str | None, limit: int
    ) -> list[StoredPost]:
        """The chat's newest ``limit`` posts written before post ``before``, oldest first."""
        sql = (
            "SELECT c.post_id, MIN(o.seq) AS first FROM agent_message_chat c "
            "JOIN agent_message_order o ON o.message_id = c.message_id WHERE c.chat_id = ? "
            "GROUP BY c.post_id"
        )
        params: list[object] = [chat_id]
        if before is not None:
            sql += f" HAVING MIN(o.seq) < {POST_SEQ_OF}"
            params.append(before)
        params.append(limit)
        async with self._db.query(sql + " ORDER BY first DESC LIMIT ?", params) as cur:
            post_ids = [str(r["post_id"]) async for r in cur]
        return list((await self._posts_by_id(post_ids)).values())

    async def get_last_posts(self, chat_ids: Sequence[str]) -> dict[str, StoredPost]:
        """Each chat's newest post, for many chats at once (a chat with none is left out)."""
        newest: dict[str, str] = {}
        for part in chunks(chat_ids):
            async with self._db.query(
                "SELECT chat_id, post_id FROM (SELECT c.chat_id, c.post_id, ROW_NUMBER() OVER "
                "(PARTITION BY c.chat_id ORDER BY MIN(o.seq) DESC) AS newest_first "
                "FROM agent_message_chat c JOIN agent_message_order o "
                "ON o.message_id = c.message_id "
                f"WHERE c.chat_id IN ({', '.join('?' for _ in part)}) "
                "GROUP BY c.chat_id, c.post_id) AS ranked WHERE newest_first = 1",
                part,
            ) as cur:
                newest.update({str(r["chat_id"]): str(r["post_id"]) async for r in cur})
        posts = await self._posts_by_id(list(newest.values()))
        return {chat: posts[post] for chat, post in newest.items() if post in posts}

    async def get_last_post_seqs(self, chat_id: str) -> dict[str, int]:
        """Each sender's newest message in the chat as its ``seq`` (held and declined left out)."""
        async with self._db.query(
            "SELECT m.from_prefix, MAX(o.seq) AS last FROM agent_messages m "
            "JOIN agent_message_chat c ON c.message_id = m.id "
            "JOIN agent_message_order o ON o.message_id = m.id "
            "WHERE c.chat_id = ? AND c.held IS NULL GROUP BY m.from_prefix",
            (chat_id,),
        ) as cur:
            return {str(r["from_prefix"]): int(r["last"]) async for r in cur}

    async def get_last_question(
        self, chat_id: str, *, asker: str, answerer: str, before_seq: int
    ) -> StoredChatMessage | None:
        """``asker``'s newest message to ``answerer`` in the chat written before ``before_seq``,
        unless ``answerer`` has written back to ``asker`` there since (a held or declined
        message is not written back: the asker never got it)."""
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} WHERE c.chat_id = ? AND m.from_prefix = ? "
            "AND m.to_prefix = ? AND o.seq < ? AND c.held IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM agent_messages m2 "
            "JOIN agent_message_chat c2 ON c2.message_id = m2.id "
            "JOIN agent_message_order o2 ON o2.message_id = m2.id "
            "WHERE c2.chat_id = c.chat_id AND m2.from_prefix = ? AND m2.to_prefix = ? "
            "AND c2.held IS NULL AND o2.seq > o.seq AND o2.seq < ?) "
            "ORDER BY o.seq DESC LIMIT 1",
            (chat_id, asker, answerer, before_seq, answerer, asker, before_seq),
        ) as cur:
            row = await cur.fetchone()
        return _message(row) if row is not None else None

    async def list_held(self, chat_id: str | None) -> list[StoredChatMessage]:
        """Rows waiting for the owner's approval, oldest first (one chat or all)."""
        sql = f"SELECT {_ROW_COLUMNS} {_ROW_FROM} WHERE c.held = 'approval'"
        params: list[object] = []
        if chat_id is not None:
            sql += " AND c.chat_id = ?"
            params.append(chat_id)
        async with self._db.query(sql + " ORDER BY o.seq", params) as cur:
            return [_message(r) async for r in cur]

    async def list_open_question_recipients(
        self, askers: Sequence[str], *, since: str
    ) -> dict[str, list[str]]:
        """For each of ``askers``, who it asked something since ``since`` (a new message, not a
        reply, and not held) and has not written back to it in that chat since (a held or
        declined answer does not count), first asked first; an asker with none is left out."""
        asked: dict[str, list[str]] = {}
        for part in chunks(askers):
            async with self._db.query(
                "SELECT m.from_prefix, m.to_prefix, MIN(o.seq) AS first FROM agent_messages m "
                "JOIN agent_message_chat c ON c.message_id = m.id "
                "JOIN agent_message_order o ON o.message_id = m.id "
                f"WHERE m.from_prefix IN ({', '.join('?' for _ in part)}) "
                "AND m.reply_to IS NULL AND c.held IS NULL "
                "AND c.notice = 0 AND m.created_at >= ? "
                "AND NOT EXISTS (SELECT 1 FROM agent_messages m2 "
                "JOIN agent_message_chat c2 ON c2.message_id = m2.id "
                "JOIN agent_message_order o2 ON o2.message_id = m2.id "
                "WHERE c2.chat_id = c.chat_id AND m2.from_prefix = m.to_prefix "
                "AND m2.to_prefix = m.from_prefix AND c2.held IS NULL AND o2.seq > o.seq) "
                "GROUP BY m.from_prefix, m.to_prefix ORDER BY first",
                (*part, since),
            ) as cur:
                async for r in cur:
                    asked.setdefault(str(r["from_prefix"]), []).append(str(r["to_prefix"]))
        return asked

    async def count_held_from(self, prefixes: Sequence[str]) -> dict[str, int]:
        """Messages from each of ``prefixes`` waiting for the owner's approval (none: left out)."""
        held: dict[str, int] = {}
        for part in chunks(prefixes):
            async with self._db.query(
                "SELECT m.from_prefix, COUNT(*) AS n FROM agent_message_chat c "
                "JOIN agent_messages m ON m.id = c.message_id "
                f"WHERE c.held = 'approval' AND m.from_prefix IN ({', '.join('?' for _ in part)}) "
                "GROUP BY m.from_prefix",
                part,
            ) as cur:
                held.update({str(r["from_prefix"]): int(r["n"]) async for r in cur})
        return held

    async def count_held_by_chat(self, chat_ids: Sequence[str]) -> dict[str, int]:
        """Messages waiting for the owner's approval in each of ``chat_ids`` (none: left out),
        counted without reading them."""
        held: dict[str, int] = {}
        for part in chunks(chat_ids):
            async with self._db.query(
                "SELECT chat_id, COUNT(*) AS n FROM agent_message_chat WHERE held = 'approval' "
                f"AND chat_id IN ({', '.join('?' for _ in part)}) GROUP BY chat_id",
                part,
            ) as cur:
                held.update({str(r["chat_id"]): int(r["n"]) async for r in cur})
        return held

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
        """Replace a queued row's body; False once it was read, received or a turn took it."""
        changed = await self._db.execute(
            "UPDATE agent_messages SET body = ? WHERE id = ? AND acked_at IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM agent_turn_messages t WHERE t.message_id = ?) "
            "AND NOT EXISTS (SELECT 1 FROM agent_message_deliveries d WHERE d.message_id = ?)",
            (body, message_id, message_id, message_id),
        )
        return changed == 1

    @writes
    async def delete_unread_message(self, message_id: str) -> bool:
        """Remove a queued row; False once it was read, received or a turn took it."""
        changed = await self._db.execute(
            "DELETE FROM agent_messages WHERE id = ? AND acked_at IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM agent_turn_messages t WHERE t.message_id = ?) "
            "AND NOT EXISTS (SELECT 1 FROM agent_message_deliveries d WHERE d.message_id = ?)",
            (message_id, message_id, message_id),
        )
        return changed == 1


class _BacklogFull(Exception):
    """Rolls a post back when one recipient's unread backlog is full."""


__all__ = ["AgentChatPostsMixin"]
