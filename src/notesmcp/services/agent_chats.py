"""Agent chats from the owner's side: posting in a chat, where tags and replies pick who reads."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from notesmcp.agents import chat_routing, messaging
from notesmcp.core.errors import ConflictError, NotFoundError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.services.agent_sessions import STATE_TEXT

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache import StoredChatMessage, StoredTurn
    from notesmcp.cache.unified import UnifiedCache

CHAT_MODES: Final = frozenset({"approve", "auto"})
DECLINED_NOTICE: Final = "The person did not send your message to {name}."
PAUSED_REASON: Final = "Paused after replies in a row"
_AGENT_DOWN: Final = frozenset({"stopped", "failed"})
_TURN_FAILED: Final = frozenset({"failed", "timed_out"})


@dataclass(frozen=True, slots=True)
class StatusView:
    """What the person sees under a message to an agent; ``reason`` explains a wait or failure."""

    kind: str
    reason: str | None


async def member_names(cache: UnifiedCache, chat_id: str) -> dict[str, str]:
    """Each agent in the chat, prefix to display name (the prefix when it never registered)."""
    names: dict[str, str] = {}
    for member in await cache.chat_members(chat_id):
        agent = await cache.get_agent(member.prefix)
        names[member.prefix] = str(agent["display_name"]) if agent else member.prefix
    return names


async def post_from_owner(
    cache: UnifiedCache,
    wake: WakeRegistry,
    *,
    owner_prefix: str,
    chat_id: str,
    body: str,
    reply_to: str | None,
    publish_event: messaging.EventPublisher | None = None,
) -> messaging.SentPost:
    """Post the owner's ``body`` in a chat: to the tagged agents, the replied-to agent, or all.

    The owner's posts are never held, and posting lifts the chat's loop pause.
    """
    chat = await cache.get_chat(chat_id)
    if chat is None:
        raise NotFoundError(f"chat not found: {chat_id}")
    names = await member_names(cache, chat_id)
    mentions = chat_routing.parse_mentions(body, names)
    reply_author = await _reply_author(cache, chat_id, reply_to)
    recipients = chat_routing.resolve_recipients(
        list(names), mentions=mentions, reply_to_author=reply_author
    )
    if not recipients:
        raise ValidationError(field="body", reason="nobody in this chat can read that message")
    async with cache.transaction():
        sent = await messaging.send_post(
            cache,
            wake,
            from_prefix=owner_prefix,
            to_prefixes=recipients,
            body=body,
            reply_to=reply_to,
            chat_id=chat_id,
            mentions=mentions,
            publish_event=publish_event,
        )
        if chat.reply_count or chat.paused_at:
            await cache.update_chat(chat_id, reply_count=0, paused_at=None)
    return sent


async def _reply_author(cache: UnifiedCache, chat_id: str, reply_to: str | None) -> str | None:
    if reply_to is None:
        return None
    replied = await cache.get_chat_message(reply_to)
    if replied is None or replied.chat_id != chat_id:
        raise NotFoundError(f"message not found in this chat: {reply_to}")
    return replied.from_prefix


async def approve(
    cache: UnifiedCache,
    wake: WakeRegistry,
    message_ids: list[str],
    *,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Send messages that wait for the person's approval, waking their recipients."""
    async with cache.transaction():
        rows = [await _held_row(cache, message_id) for message_id in message_ids]
        await cache.set_held(message_ids, None)
        for row in rows:
            await _deliver(cache, wake, row, publish_event)
        for chat_id in dict.fromkeys(row.chat_id for row in rows):
            await messaging.announce_chat(cache, publish_event, chat_id=chat_id, change="held")


async def edit_and_send(
    cache: UnifiedCache,
    wake: WakeRegistry,
    message_id: str,
    body: str,
    *,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Send a waiting message with the person's wording instead of the agent's."""
    messaging.check_body(body)
    async with cache.transaction():
        row = await _held_row(cache, message_id)
        await cache.set_held([message_id], None, body=body, edited_by="person")
        await _deliver(cache, wake, row, publish_event)
        await messaging.announce_chat(cache, publish_event, chat_id=row.chat_id, change="held")


async def decline(
    cache: UnifiedCache, message_id: str, *, publish_event: messaging.EventPublisher | None = None
) -> None:
    """Keep a waiting message from its recipient and tell the sending agent, without waking it."""
    async with cache.transaction():
        row = await _held_row(cache, message_id)
        await cache.set_held([message_id], "declined")
        names = await member_names(cache, row.chat_id)
        name = names.get(row.to_prefix, row.to_prefix)
        now = datetime.now(UTC).isoformat()
        notice_id = new_ulid()
        await cache.insert_post(
            chat_id=row.chat_id,
            post_id=notice_id,
            message_ids=[notice_id],
            to_prefixes=[row.from_prefix],
            from_prefix=chat_routing.LOOPBACK_PREFIX,
            body=DECLINED_NOTICE.format(name=name),
            reply_to=row.id,
            mentions=None,
            held=None,
            notice=True,
            created_at=now,
            max_unacked=messaging.MAX_UNACKED_PER_PAIR,
            prune_acked_before=(datetime.now(UTC) - messaging.ACKED_MESSAGE_RETENTION).isoformat(),
        )
        await messaging.announce_chat(cache, publish_event, chat_id=row.chat_id, change="held")


async def set_mode(
    cache: UnifiedCache,
    wake: WakeRegistry,
    chat_id: str,
    mode: str,
    *,
    send_waiting: bool,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Switch a chat between Approve each and Auto; Auto can also send what is waiting."""
    if mode not in CHAT_MODES:
        raise ValidationError(field="mode", reason="mode is approve or auto")
    async with cache.transaction():
        if await cache.get_chat(chat_id) is None:
            raise NotFoundError(f"chat not found: {chat_id}")
        await cache.update_chat(chat_id, mode=mode)
        if mode == "auto" and send_waiting:
            waiting = await cache.list_held(chat_id)
            await cache.set_held([row.id for row in waiting], None)
            for row in waiting:
                await _deliver(cache, wake, row, publish_event)
        await messaging.announce_chat(cache, publish_event, chat_id=chat_id, change="mode")


async def edit_queued(
    cache: UnifiedCache,
    message_id: str,
    body: str,
    *,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Change the person's message before its agent starts on it (409 once it has)."""
    messaging.check_body(body)
    async with cache.transaction():
        row = await _own_queued_row(cache, message_id)
        if not await cache.update_unread_body(message_id, body):
            raise _already_started(message_id)
        await messaging.announce_chat(cache, publish_event, chat_id=row.chat_id, change="post")


async def remove_queued(
    cache: UnifiedCache, message_id: str, *, publish_event: messaging.EventPublisher | None = None
) -> None:
    """Take back the person's message before its agent starts on it (409 once it has)."""
    async with cache.transaction():
        row = await _own_queued_row(cache, message_id)
        if not await cache.delete_unread_message(message_id):
            raise _already_started(message_id)
        await messaging.announce_chat(cache, publish_event, chat_id=row.chat_id, change="post")


def message_status(
    row: StoredChatMessage,
    *,
    turn: StoredTurn | None,
    agent_state: str | None,
    chat_paused: bool,
    replied: bool,
) -> StatusView:
    """The status of a message to an agent (design §7.2).

    ``turn`` is the latest turn that took the message, ``agent_state`` the recipient's managed
    state (None for an agent run outside this server), ``replied`` whether its recipient has
    answered it since.
    """
    if row.held == "approval":
        return StatusView("waiting_for_approval", None)
    if row.held == "declined":
        return StatusView("not_sent", None)
    if turn is not None:
        if turn.outcome == "working":
            return StatusView("read", None)
        if turn.outcome == "done":
            return StatusView("answered" if turn.reply_message_id else "read", None)
        # Unread after a failed turn means another attempt is coming.
        if turn.outcome in _TURN_FAILED and row.acked_at is not None:
            return StatusView("failed", turn.error)
    elif row.acked_at is not None:
        return StatusView("answered" if replied else "read", None)
    if agent_state in _AGENT_DOWN:
        return StatusView("waiting", STATE_TEXT[agent_state])
    if chat_paused:
        return StatusView("waiting", PAUSED_REASON)
    if agent_state == "working" and turn is None:
        return StatusView("queued", None)
    return StatusView("sent", None)


async def _held_row(cache: UnifiedCache, message_id: str) -> StoredChatMessage:
    row = await cache.get_chat_message(message_id)
    if row is None:
        raise NotFoundError(f"message not found: {message_id}")
    if row.held != "approval":
        raise ConflictError(
            "that message is no longer waiting for approval", details={"message_id": message_id}
        )
    return row


async def _deliver(
    cache: UnifiedCache,
    wake: WakeRegistry,
    row: StoredChatMessage,
    publish_event: messaging.EventPublisher | None,
) -> None:
    await messaging.announce_delivery(
        cache,
        wake,
        publish_event,
        message_id=row.id,
        from_prefix=row.from_prefix,
        to_prefix=row.to_prefix,
    )


async def _own_queued_row(cache: UnifiedCache, message_id: str) -> StoredChatMessage:
    row = await cache.get_chat_message(message_id)
    if row is None:
        raise _already_started(message_id)
    if not await chat_routing.is_owner(cache, row.from_prefix):
        raise ConflictError(
            "only your own messages can be changed", details={"message_id": message_id}
        )
    return row


def _already_started(message_id: str) -> ConflictError:
    return ConflictError(
        "the agent already started on that message", details={"message_id": message_id}
    )


__all__ = [
    "CHAT_MODES",
    "DECLINED_NOTICE",
    "StatusView",
    "approve",
    "decline",
    "edit_and_send",
    "edit_queued",
    "member_names",
    "message_status",
    "post_from_owner",
    "remove_queued",
    "set_mode",
]
