"""Agent chats from the owner's side: posting in a chat, where tags and replies pick who reads."""

from __future__ import annotations

from typing import TYPE_CHECKING

from notesmcp.agents import chat_routing, messaging
from notesmcp.core.errors import NotFoundError, ValidationError

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache.unified import UnifiedCache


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


__all__ = ["member_names", "post_from_owner"]
