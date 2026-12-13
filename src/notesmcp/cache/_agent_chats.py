"""Agent chats: which inbox rows belong together, who is in each chat, and what is held back.

A post is one message to one or more agents, stored as one inbox row per recipient that share a
``post_id``. The inbox rules (caps, wake-ups) stay in ``agents.messaging``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from notesmcp.cache._agent_messages import AgentMessagesMixin
from notesmcp.cache._protocols import writes
from notesmcp.core.ulid import new_ulid

Mentions = list[str] | Literal["all"] | None

_CHAT_COLUMNS = (
    "id, kind, name, mode, reply_count, paused_at, created_at, last_activity_at, archived_at"
)
_CHAT_FIELDS = frozenset({"name", "mode", "reply_count", "paused_at", "last_activity_at",
                          "archived_at"})  # fmt: skip
_ROW_COLUMNS = (
    "m.id, c.chat_id, c.post_id, m.from_prefix, m.to_prefix, m.reply_to, m.body, m.created_at, "
    "m.acked_at, c.mentions, c.held, c.edited_by, c.notice"
)


@dataclass(frozen=True, slots=True)
class StoredChat:
    id: str
    kind: str
    name: str | None
    mode: str
    reply_count: int
    paused_at: str | None
    created_at: str
    last_activity_at: str
    archived_at: str | None


@dataclass(frozen=True, slots=True)
class StoredMember:
    chat_id: str
    prefix: str
    last_seen_message_id: str | None


@dataclass(frozen=True, slots=True)
class StoredChatMessage:
    id: str
    chat_id: str
    post_id: str
    from_prefix: str
    to_prefix: str
    reply_to: str | None
    body: str
    created_at: str
    acked_at: str | None
    mentions: Mentions
    held: str | None
    edited_by: str | None
    notice: bool


@dataclass(frozen=True, slots=True)
class StoredPost:
    """One post and the inbox row each of its recipients got."""

    post_id: str
    chat_id: str
    from_prefix: str
    reply_to: str | None
    body: str
    created_at: str
    mentions: Mentions
    held: str | None
    edited_by: str | None
    notice: bool
    messages: tuple[StoredChatMessage, ...]


def direct_chat_id(prefix: str) -> str:
    return f"direct:{prefix}"


def pair_chat_id(a: str, b: str) -> str:
    low, high = sorted((a, b))
    return f"pair:{low}:{high}"


def _chat(row: Any) -> StoredChat:
    r = dict(row)
    return StoredChat(**{**r, "reply_count": int(r["reply_count"])})


def _mentions(raw: str | None) -> Mentions:
    if raw is None:
        return None
    value = json.loads(raw)
    return "all" if value == "all" else [str(p) for p in value]


def _message(row: Any) -> StoredChatMessage:
    r = dict(row)
    return StoredChatMessage(
        **{**r, "mentions": _mentions(r["mentions"]), "notice": bool(r["notice"])}
    )


def _post(rows: list[StoredChatMessage]) -> StoredPost:
    first = rows[0]
    return StoredPost(
        post_id=first.post_id,
        chat_id=first.chat_id,
        from_prefix=first.from_prefix,
        reply_to=first.reply_to,
        body=first.body,
        created_at=first.created_at,
        mentions=first.mentions,
        held=first.held,
        edited_by=first.edited_by,
        notice=first.notice,
        messages=tuple(rows),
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

    async def ensure_direct_chat(self, prefix: str, *, now: str) -> StoredChat:
        """The owner's chat with one agent, created on first use (always Auto)."""
        return await self._ensure_chat(direct_chat_id(prefix), "direct", "auto", [prefix], now)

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
        self, *, before: str | None, limit: int, include_archived: bool
    ) -> list[StoredChat]:
        """Chats by latest activity, newest first; ``before`` is a ``last_activity_at`` cursor."""
        sql = [f"SELECT {_CHAT_COLUMNS} FROM agent_chats WHERE TRUE"]
        params: list[object] = []
        if not include_archived:
            sql.append("AND archived_at IS NULL")
        if before is not None:
            sql.append("AND last_activity_at < ?")
            params.append(before)
        sql.append("ORDER BY last_activity_at DESC, id DESC LIMIT ?")
        params.append(limit)
        async with self._db.query(" ".join(sql), params) as cur:
            return [_chat(r) async for r in cur]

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

    @writes
    async def set_chat_members(self, chat_id: str, members: Sequence[str]) -> None:
        """Make ``members`` the chat's agents, keeping the seen cursor of those who stay."""
        db = self._db
        keep = list(dict.fromkeys(members))
        marks = ", ".join("?" for _ in keep) or "NULL"
        await db.execute(
            f"DELETE FROM agent_chat_members WHERE chat_id = ? AND prefix NOT IN ({marks})",
            (chat_id, *keep),
        )
        for prefix in keep:
            await db.execute(
                "INSERT INTO agent_chat_members (chat_id, prefix) VALUES (?, ?) "
                "ON CONFLICT DO NOTHING",
                (chat_id, prefix),
            )

    async def chat_members(self, chat_id: str) -> list[StoredMember]:
        async with self._db.query(
            "SELECT chat_id, prefix, last_seen_message_id FROM agent_chat_members "
            "WHERE chat_id = ? ORDER BY prefix",
            (chat_id,),
        ) as cur:
            return [StoredMember(**dict(r)) async for r in cur]

    async def chats_of_member(self, prefix: str) -> list[str]:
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

    async def current_turn_chat(self, prefix: str) -> str | None:
        """The chat of the message the managed agent with key ``prefix`` is answering now."""
        async with self._db.query(
            "SELECT c.chat_id FROM agent_turns t "
            "JOIN managed_agents a ON a.id = t.agent_id "
            "JOIN agent_message_chat c ON c.message_id = t.message_id "
            "WHERE a.key_prefix = ? AND t.outcome = 'working' "
            "ORDER BY t.started_at DESC LIMIT 1",
            (prefix,),
        ) as cur:
            row = await cur.fetchone()
        return str(row["chat_id"]) if row is not None else None

    async def list_unread_chat_rows(self, prefix: str, *, limit: int) -> list[StoredChatMessage]:
        """Unread rows to ``prefix`` that its agent may see, in inbox order, with their chat."""
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} FROM agent_messages m "
            "JOIN agent_message_chat c ON c.message_id = m.id "
            "JOIN agent_message_order o ON o.message_id = m.id "
            "WHERE m.to_prefix = ? AND m.acked_at IS NULL AND c.held IS NULL "
            "ORDER BY o.seq ASC LIMIT ?",
            (prefix, limit),
        ) as cur:
            return [_message(r) async for r in cur]

    async def list_chat_context(
        self, chat_id: str, prefix: str, *, after: str | None, before: str, limit: int
    ) -> list[StoredChatMessage]:
        """Posts ``prefix`` neither sent nor got, after row ``after`` and before row ``before``.

        The newest ``limit`` of them, one row per post, oldest first; held, declined and notice
        posts are left out.
        """
        sql = [
            "SELECT c.post_id, MIN(m.id) AS id FROM agent_message_chat c "
            "JOIN agent_messages m ON m.id = c.message_id "
            "WHERE c.chat_id = ? AND c.held IS NULL AND c.notice = 0 AND m.from_prefix <> ? "
            "AND c.post_id < (SELECT post_id FROM agent_message_chat WHERE message_id = ?) "
            "AND c.post_id NOT IN (SELECT c2.post_id FROM agent_message_chat c2 "
            "JOIN agent_messages m2 ON m2.id = c2.message_id "
            "WHERE c2.chat_id = ? AND m2.to_prefix = ?)"
        ]
        params: list[object] = [chat_id, prefix, before, chat_id, prefix]
        if after is not None:
            sql.append(
                "AND c.post_id > (SELECT post_id FROM agent_message_chat WHERE message_id = ?)"
            )
            params.append(after)
        sql.append("GROUP BY c.post_id ORDER BY c.post_id DESC LIMIT ?")
        params.append(limit)
        async with self._db.query(" ".join(sql), params) as cur:
            ids = [str(r["id"]) async for r in cur]
        if not ids:
            return []
        marks = ", ".join("?" for _ in ids)
        async with self._db.query(
            f"SELECT {_ROW_COLUMNS} FROM agent_messages m "
            f"JOIN agent_message_chat c ON c.message_id = m.id WHERE m.id IN ({marks}) "
            "ORDER BY c.post_id",
            ids,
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

    async def working_prefixes(self, prefixes: Sequence[str]) -> set[str]:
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
