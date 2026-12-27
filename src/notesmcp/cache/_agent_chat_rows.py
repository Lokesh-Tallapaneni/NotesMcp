"""Agent chat rows: the stored shapes of chats, members, inbox rows and posts, and how a query
row becomes one. Every chat row query selects ``_ROW_COLUMNS`` ``_ROW_FROM``."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

Mentions = list[str] | Literal["all"] | None

_CHAT_COLUMNS = (
    "id, kind, name, mode, reply_count, paused_at, created_at, last_activity_at, archived_at"
)
# Conversations an automation started are listed under its runs, not with the others.
NOT_A_RUN = "NOT EXISTS (SELECT 1 FROM automation_chats ac WHERE ac.chat_id = {chat})"
LISTED_CHAT = NOT_A_RUN.format(chat="agent_chats.id")
_CHAT_FIELDS = frozenset({"name", "mode", "reply_count", "paused_at", "last_activity_at",
                          "archived_at"})  # fmt: skip
_ROW_COLUMNS = (
    "m.id, c.chat_id, c.post_id, m.from_prefix, m.to_prefix, m.reply_to, m.body, m.created_at, "
    "m.acked_at, c.mentions, c.held, c.edited_by, c.notice, o.seq, d.delivered_at, "
    "COALESCE(h.hop, 0) AS hop"
)
# Every chat row query reads from here: rows are ordered by ``seq`` (insertion), never by id,
# since ids minted by two processes (stdio and --web) do not sort in writing order.
_ROW_FROM = (
    "FROM agent_messages m JOIN agent_message_chat c ON c.message_id = m.id "
    "JOIN agent_message_order o ON o.message_id = m.id "
    "LEFT JOIN agent_message_deliveries d ON d.message_id = m.id "
    "LEFT JOIN agent_message_hops h ON h.message_id = m.id"
)
# The insertion order of one message.
SEQ_OF = "(SELECT seq FROM agent_message_order WHERE message_id = ?)"
# A post's place by any row of it that is left: retention may have removed the one whose id
# is the post id while another recipient's row remains.
POST_SEQ_OF = (
    "(SELECT MIN(po.seq) FROM agent_message_chat pc JOIN agent_message_order po "
    "ON po.message_id = pc.message_id WHERE pc.post_id = ?)"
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
    seq: int
    # When the recipient first received it outside a turn (recv, drain or its thread history).
    delivered_at: str | None
    # Times agents answered each other to get here (see chat_routing.MAX_HOPS).
    hop: int = 0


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
    hop: int = 0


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
        hop=first.hop,
    )
