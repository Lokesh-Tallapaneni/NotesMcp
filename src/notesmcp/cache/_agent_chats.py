"""Agent chats: which inbox rows belong together, who is in each chat, and what is held back.

A post is one message to one or more agents, stored as one inbox row per recipient that share a
``post_id``. The inbox rules (caps, wake-ups) stay in ``agents.messaging``.
"""

from __future__ import annotations

from collections.abc import Sequence

from notesmcp.cache._agent_chat_rows import (
    _CHAT_COLUMNS,
    _CHAT_FIELDS,
    _ROW_COLUMNS,
    _ROW_FROM,
    SEQ_OF,
    Mentions,
    StoredChat,
    StoredChatMessage,
    StoredMember,
    StoredPost,
    _chat,
    _message,
    direct_chat_id,
    pair_chat_id,
)
from notesmcp.cache._agent_messages import AgentMessagesMixin
from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks
from notesmcp.core.ulid import new_ulid

# Rows for the person (the loopback prefix, bound first, or a person key) after their read mark.
_UNREAD_FOR_PERSON = (
    "LEFT JOIN agent_chat_seen s ON s.chat_id = c.chat_id "
    "WHERE c.held IS NULL AND o.seq > COALESCE(s.seen_seq, 0) AND (m.to_prefix = ? "
    "OR m.to_prefix IN (SELECT prefix FROM api_keys WHERE kind = 'person' "
    "AND revoked_at IS NULL))"
)


class AgentChatsMixin(AgentMessagesMixin):
    """Chat rows in and out; routing and approval rules live in ``services.agent_chats``."""

    @writes
    async def _ensure_chat(
        self, chat_id: str, kind: str, mode: str, members: Sequence[str], now: str
    ) -> StoredChat:
        db = self._db
        await db.execute(
            "INSERT INTO agent_chats (id, kind, name, mode, created_at, last_activity_at) "
            "VALUES (?, ?, NULL, ?, ?, ?) ON CONFLICT (id) DO NOTHING",
            (chat_id, kind, mode, now, now),
        )
        for prefix in members:
            await db.execute(
                "INSERT INTO agent_chat_members (chat_id, prefix) VALUES (?, ?) "
                "ON CONFLICT DO NOTHING",
                (chat_id, prefix),
            )
        chat = await self.get_chat(chat_id)
        assert chat is not None
        return chat

    @writes
    async def ensure_direct_chat(self, prefix: str, *, now: str) -> StoredChat:
        """The owner's chat with one agent, created on first use (always Auto)."""
        return await self._ensure_chat(direct_chat_id(prefix), "direct", "auto", [prefix], now)

    @writes
    async def ensure_pair_chat(self, a: str, b: str, *, mode: str, now: str) -> StoredChat:
        """The chat of two agents, created on first use in ``mode``."""
        return await self._ensure_chat(pair_chat_id(a, b), "pair", mode, sorted((a, b)), now)

    @writes
    async def create_group_chat(
        self, name: str, members: Sequence[str], *, mode: str, now: str
    ) -> StoredChat:
        chat_id = f"group:{new_ulid()}"
        await self._db.execute(
            "INSERT INTO agent_chats (id, kind, name, mode, created_at, last_activity_at) "
            "VALUES (?, 'group', ?, ?, ?, ?)",
            (chat_id, name, mode, now, now),
        )
        await self.set_chat_members(chat_id, members)
        chat = await self.get_chat(chat_id)
        assert chat is not None
        return chat

    async def get_chat(self, chat_id: str) -> StoredChat | None:
        async with self._db.query(
            f"SELECT {_CHAT_COLUMNS} FROM agent_chats WHERE id = ?", (chat_id,)
        ) as cur:
            row = await cur.fetchone()
        return _chat(row) if row is not None else None

    async def list_chats(
        self,
        *,
        before: tuple[str, str] | None,
        limit: int,
        archived: bool,
    ) -> list[StoredChat]:
        """The open chats (or the archived ones) by latest activity, newest first, after the
        ``(last_activity_at, id)`` cursor ``before``."""
        sql = [f"SELECT {_CHAT_COLUMNS} FROM agent_chats WHERE TRUE"]
        params: list[object] = []
        sql.append("AND archived_at IS NOT NULL" if archived else "AND archived_at IS NULL")
        if before is not None:
            sql.append("AND (last_activity_at < ? OR (last_activity_at = ? AND id < ?))")
            params.extend([before[0], before[0], before[1]])
        sql.append("ORDER BY last_activity_at DESC, id DESC LIMIT ?")
        params.append(limit)
        async with self._db.query(" ".join(sql), params) as cur:
            return [_chat(r) async for r in cur]

    async def get_newest_unread_by_chat(self, loopback: str) -> dict[str, StoredChatMessage]:
        """Per chat, the newest message for the person (``loopback`` or a person key) after their
        read mark; a chat with none is left out.

        Held rows are the Waiting for you queue, not unread messages.
        """
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} {_UNREAD_FOR_PERSON} ORDER BY o.seq ASC",
            (loopback,),
        ) as cur:
            return {row.chat_id: row async for row in (_message(r) async for r in cur)}

    async def get_newest_unread(self, chat_id: str, loopback: str) -> StoredChatMessage | None:
        """:meth:`get_newest_unread_by_chat` for one chat, without reading the others."""
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} {_UNREAD_FOR_PERSON} AND c.chat_id = ? "
            "ORDER BY o.seq DESC LIMIT 1",
            (loopback, chat_id),
        ) as cur:
            row = await cur.fetchone()
        return _message(row) if row is not None else None

    async def get_chats(self, chat_ids: Sequence[str]) -> dict[str, StoredChat]:
        """The chats among ``chat_ids`` that exist, by id, in one read per chunk."""
        found: dict[str, StoredChat] = {}
        for part in chunks(chat_ids):
            async with self._db.query(
                f"SELECT {_CHAT_COLUMNS} FROM agent_chats "
                f"WHERE id IN ({', '.join('?' for _ in part)})",
                part,
            ) as cur:
                found.update({chat.id: chat async for chat in (_chat(r) async for r in cur)})
        return found

    @writes
    async def mark_chat_seen(self, chat_id: str) -> None:
        """Mark everything in ``chat_id`` so far as read by the person."""
        await self._db.execute(
            "INSERT INTO agent_chat_seen (chat_id, seen_seq) "
            "SELECT ?, COALESCE(MAX(o.seq), 0) FROM agent_message_order o "
            "JOIN agent_message_chat c ON c.message_id = o.message_id WHERE c.chat_id = ? "
            "ON CONFLICT (chat_id) DO UPDATE SET seen_seq = excluded.seen_seq",
            (chat_id, chat_id),
        )

    @writes
    async def update_chat(self, chat_id: str, /, **fields: object) -> None:
        unknown = set(fields) - _CHAT_FIELDS
        if unknown:
            raise ValueError(f"not chat fields: {sorted(unknown)}")
        if not fields:
            return
        sets = ", ".join(f"{name} = ?" for name in fields)
        await self._db.execute(
            f"UPDATE agent_chats SET {sets} WHERE id = ?", (*fields.values(), chat_id)
        )
        # Every resume, whatever paused the chat, ends a pause by the person too.
        if "paused_at" in fields and fields["paused_at"] is None:
            await self._db.execute(
                "DELETE FROM agent_chat_paused_by_you WHERE chat_id = ?", (chat_id,)
            )

    @writes
    async def set_chat_paused_by_you(self, chat_id: str, *, now: str) -> None:
        """Pause ``chat_id`` for the person: no agent takes a message in it until resumed."""
        await self._db.execute("UPDATE agent_chats SET paused_at = ? WHERE id = ?", (now, chat_id))
        await self._db.execute(
            "INSERT INTO agent_chat_paused_by_you (chat_id, at) VALUES (?, ?) "
            "ON CONFLICT (chat_id) DO NOTHING",
            (chat_id, now),
        )

    async def list_chats_paused_by_you(self, chat_ids: Sequence[str]) -> set[str]:
        """Which of ``chat_ids`` the person paused, in one read per chunk."""
        paused: set[str] = set()
        for part in chunks(chat_ids):
            async with self._db.query(
                "SELECT chat_id FROM agent_chat_paused_by_you "
                f"WHERE chat_id IN ({', '.join('?' for _ in part)})",
                part,
            ) as cur:
                paused.update([str(r["chat_id"]) async for r in cur])
        return paused

    async def is_chat_paused_by_you(self, chat_id: str) -> bool:
        async with self._db.query(
            "SELECT 1 FROM agent_chat_paused_by_you WHERE chat_id = ?", (chat_id,)
        ) as cur:
            return await cur.fetchone() is not None

    @writes
    async def set_chat_members(self, chat_id: str, members: Sequence[str]) -> None:
        """Make ``members`` the chat's agents, keeping the seen cursor of those who stay."""
        db = self._db
        keep = list(dict.fromkeys(members))
        if keep:
            marks = ", ".join("?" for _ in keep)
            await db.execute(
                f"DELETE FROM agent_chat_members WHERE chat_id = ? AND prefix NOT IN ({marks})",
                (chat_id, *keep),
            )
        else:
            await db.execute("DELETE FROM agent_chat_members WHERE chat_id = ?", (chat_id,))
        for prefix in keep:
            await db.execute(
                "INSERT INTO agent_chat_members (chat_id, prefix) VALUES (?, ?) "
                "ON CONFLICT DO NOTHING",
                (chat_id, prefix),
            )

    async def list_members_of_chats(self, chat_ids: Sequence[str]) -> dict[str, list[str]]:
        """Each chat's member prefixes, sorted, for many chats at once."""
        members: dict[str, list[str]] = {c: [] for c in chat_ids}
        for part in chunks(chat_ids):
            async with self._db.query(
                "SELECT chat_id, prefix FROM agent_chat_members "
                f"WHERE chat_id IN ({', '.join('?' for _ in part)}) ORDER BY prefix",
                part,
            ) as cur:
                async for r in cur:
                    members[str(r["chat_id"])].append(str(r["prefix"]))
        return members

    async def list_chat_members(self, chat_id: str) -> list[StoredMember]:
        async with self._db.query(
            "SELECT chat_id, prefix, last_seen_message_id FROM agent_chat_members "
            "WHERE chat_id = ? ORDER BY prefix",
            (chat_id,),
        ) as cur:
            return [StoredMember(**dict(r)) async for r in cur]

    @writes
    async def remove_chat_member(self, prefix: str) -> list[str]:
        """A deleted agent leaves its groups; messages to or from it waiting for approval are
        declined. Returns the chats that changed."""
        changed = set(await self.list_member_chats(prefix))
        await self._db.execute(
            "DELETE FROM agent_chat_members WHERE prefix = ? "
            "AND chat_id IN (SELECT id FROM agent_chats WHERE kind = 'group')",
            (prefix,),
        )
        # The group keeps its members for its next conversation, so it forgets this one too.
        await self._db.execute("DELETE FROM agent_group_members WHERE prefix = ?", (prefix,))
        async with self._db.query(
            "SELECT c.message_id, c.chat_id FROM agent_message_chat c "
            "JOIN agent_messages m ON m.id = c.message_id "
            "WHERE c.held = 'approval' AND (m.to_prefix = ? OR m.from_prefix = ?)",
            (prefix, prefix),
        ) as cur:
            held = [(str(r["message_id"]), str(r["chat_id"])) async for r in cur]
        for message_id, chat_id in held:
            await self._db.execute(
                "UPDATE agent_message_chat SET held = 'declined' WHERE message_id = ?",
                (message_id,),
            )
            changed.add(chat_id)
        return sorted(changed)

    async def list_member_chats(self, prefix: str) -> list[str]:
        async with self._db.query(
            "SELECT chat_id FROM agent_chat_members WHERE prefix = ? ORDER BY chat_id", (prefix,)
        ) as cur:
            return [str(r["chat_id"]) async for r in cur]

    @writes
    async def mark_member_seen(self, chat_id: str, prefix: str, message_id: str) -> None:
        await self._db.execute(
            "UPDATE agent_chat_members SET last_seen_message_id = ? "
            "WHERE chat_id = ? AND prefix = ?",
            (message_id, chat_id, prefix),
        )

    async def get_current_turn_chats(self, prefix: str) -> list[str]:
        """The chats the managed agent with key ``prefix`` is answering in now, one per running
        conversation."""
        async with self._db.query(
            "SELECT DISTINCT c.chat_id FROM agent_turns t "
            "JOIN managed_agents a ON a.id = t.agent_id "
            "JOIN agent_message_chat c ON c.message_id = t.message_id "
            "WHERE a.key_prefix = ? AND t.outcome = 'working' ORDER BY c.chat_id",
            (prefix,),
        ) as cur:
            return [str(r["chat_id"]) async for r in cur]

    async def get_current_turn(self, prefix: str) -> tuple[str, str] | None:
        """The id and chat of the turn the managed agent with key ``prefix`` is running now."""
        async with self._db.query(
            "SELECT t.id, c.chat_id FROM agent_turns t "
            "JOIN managed_agents a ON a.id = t.agent_id "
            "JOIN agent_message_chat c ON c.message_id = t.message_id "
            "WHERE a.key_prefix = ? AND t.outcome = 'working' "
            "ORDER BY t.started_at DESC LIMIT 1",
            (prefix,),
        ) as cur:
            row = await cur.fetchone()
        return (str(row["id"]), str(row["chat_id"])) if row is not None else None

    async def list_queued_senders(self, chat_id: str, *, to_prefix: str) -> list[str]:
        """Who has messages in ``chat_id`` that ``to_prefix`` has not taken yet; a message a
        running turn took stays unacknowledged until it ends, and is not queued."""
        async with self._db.query(
            "SELECT DISTINCT m.from_prefix FROM agent_messages m "
            "JOIN agent_message_chat c ON c.message_id = m.id "
            "WHERE c.chat_id = ? AND m.to_prefix = ? AND m.acked_at IS NULL AND c.held IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM agent_turns t WHERE t.outcome = 'working' AND "
            "(t.message_id = m.id OR EXISTS (SELECT 1 FROM agent_turn_messages tm "
            "WHERE tm.turn_id = t.id AND tm.message_id = m.id)))",
            (chat_id, to_prefix),
        ) as cur:
            return [str(r["from_prefix"]) async for r in cur]

    async def list_unread_chat_rows(
        self, prefix: str, *, limit: int, skip: Sequence[str] = ()
    ) -> list[StoredChatMessage]:
        """Unread rows to ``prefix`` that its agent may see and answer now, in inbox order.

        Rows in a paused chat or one of the ``skip`` chats are left out here, not after the
        limit, so one chat's backlog cannot fill the page and hide every other chat.
        """
        skipped = list(dict.fromkeys(skip))
        not_in = f"AND c.chat_id NOT IN ({', '.join('?' * len(skipped))}) " if skipped else ""
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} "
            "JOIN agent_chats ch ON ch.id = c.chat_id "
            "WHERE m.to_prefix = ? AND m.acked_at IS NULL AND c.held IS NULL "
            f"AND ch.paused_at IS NULL {not_in}"
            "ORDER BY o.seq ASC LIMIT ?",
            (prefix, *skipped, limit),
        ) as cur:
            return [_message(r) async for r in cur]

    async def get_chat_row(self, message_id: str) -> StoredChatMessage | None:
        """One chat message as stored, read or not."""
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} WHERE m.id = ?",
            (message_id,),
        ) as cur:
            row = await cur.fetchone()
        return _message(row) if row is not None else None

    async def list_unread_rows_by_id(self, message_ids: Sequence[str]) -> list[StoredChatMessage]:
        """The rows among ``message_ids`` still unread, as stored now, in inbox order."""
        if not message_ids:
            return []
        marks = ", ".join("?" for _ in message_ids)
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} "
            f"WHERE m.id IN ({marks}) AND m.acked_at IS NULL AND c.held IS NULL "
            "ORDER BY o.seq ASC",
            list(message_ids),
        ) as cur:
            return [_message(r) async for r in cur]

    async def list_chat_context(
        self, chat_id: str, prefix: str, *, after: str | None, before: str, limit: int
    ) -> list[StoredChatMessage]:
        """Posts ``prefix`` neither sent nor got, after row ``after`` and before row ``before``.

        The newest ``limit`` of them, one row per post, oldest first; held, declined and notice
        posts are left out.
        """
        # A post's rows are written together, so comparing rows by seq orders whole posts.
        sql = [
            f"SELECT MIN(o.seq) AS first {_ROW_FROM} "
            "WHERE c.chat_id = ? AND c.held IS NULL AND c.notice = 0 AND m.from_prefix <> ? "
            f"AND o.seq < {SEQ_OF} "
            "AND c.post_id NOT IN (SELECT c2.post_id FROM agent_message_chat c2 "
            "JOIN agent_messages m2 ON m2.id = c2.message_id "
            "WHERE c2.chat_id = ? AND m2.to_prefix = ?)"
        ]
        params: list[object] = [chat_id, prefix, before, chat_id, prefix]
        if after is not None:
            sql.append(f"AND o.seq > {SEQ_OF}")
            params.append(after)
        sql.append("GROUP BY c.post_id ORDER BY first DESC LIMIT ?")
        params.append(limit)
        async with self._db.query(" ".join(sql), params) as cur:
            seqs = [int(r["first"]) async for r in cur]
        if not seqs:
            return []
        marks = ", ".join("?" for _ in seqs)
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} {_ROW_FROM} WHERE o.seq IN ({marks}) ORDER BY o.seq",
            seqs,
        ) as cur:
            return [_message(r) async for r in cur]

    @writes
    async def count_chat_reply(self, chat_id: str) -> int:
        """Count one agent-to-agent message in ``chat_id``; returns the count since last cleared."""
        await self._db.execute(
            "UPDATE agent_chats SET reply_count = reply_count + 1 WHERE id = ?", (chat_id,)
        )
        chat = await self.get_chat(chat_id)
        return chat.reply_count if chat is not None else 0

    async def list_paused_chats(self) -> list[StoredChat]:
        async with self._db.query(
            f"SELECT {_CHAT_COLUMNS} FROM agent_chats WHERE paused_at IS NOT NULL "
            "ORDER BY paused_at"
        ) as cur:
            return [_chat(r) async for r in cur]

    async def find_limited_prefixes(self, prefixes: Sequence[str]) -> set[str]:
        """Which of ``prefixes`` belong to a managed agent waiting out a usage limit."""
        if not prefixes:
            return set()
        marks = ", ".join("?" for _ in prefixes)
        async with self._db.query(
            "SELECT key_prefix FROM managed_agents "
            f"WHERE state = 'limited' AND key_prefix IN ({marks})",
            list(prefixes),
        ) as cur:
            return {str(r["key_prefix"]) async for r in cur}

    async def find_working_prefixes(self, prefixes: Sequence[str]) -> set[str]:
        """Which of ``prefixes`` belong to a managed agent that is in a turn right now."""
        if not prefixes:
            return set()
        marks = ", ".join("?" for _ in prefixes)
        async with self._db.query(
            "SELECT DISTINCT a.key_prefix FROM managed_agents a "
            "JOIN agent_turns t ON t.agent_id = a.id "
            f"WHERE t.outcome = 'working' AND a.key_prefix IN ({marks})",
            list(prefixes),
        ) as cur:
            return {str(r["key_prefix"]) async for r in cur}


__all__ = [
    "AgentChatsMixin",
    "Mentions",
    "StoredChat",
    "StoredChatMessage",
    "StoredMember",
    "StoredPost",
    "direct_chat_id",
    "pair_chat_id",
]
