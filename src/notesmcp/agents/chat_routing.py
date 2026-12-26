"""Who the owner is, which chat a message belongs to, who a post reaches, and what is held."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Literal

from notesmcp.core.errors import NotFoundError, ValidationError

if TYPE_CHECKING:
    from notesmcp.agents.messaging import SentPost
    from notesmcp.cache import StoredChat, StoredChatMessage
    from notesmcp.cache.unified import UnifiedCache

# The person at this computer; every person API key is the same owner.
LOOPBACK_PREFIX: Final[str] = "__local__"

# Two agents' own chat starts here: their messages wait for the owner until it is set to Auto.
NEW_PAIR_CHAT_MODE: Final[str] = "approve"

# How many times agents may answer each other before the next answer waits for the owner
# (Hermes caps its bot chains at 4 too); a message from the person starts the count again.
MAX_HOPS: Final[int] = 4

Mentions = list[str] | Literal["all"] | None
DeliveryStatus = Literal["delivered", "queued", "waiting_for_approval", "waiting_for_usage_limit"]

# A tag starts the text or follows a space or bracket, so an email address is not one.
_TAG_START = re.compile(r"(?:^|(?<=[\s(\[]))@", re.MULTILINE)
_ALL = "all"


async def is_owner(cache: UnifiedCache, prefix: str) -> bool:
    """Whether ``prefix`` is the person who owns this server (here, or with a person key)."""
    if prefix == LOOPBACK_PREFIX:
        return True
    key = await cache.get_active_api_key(prefix)
    return key is not None and key.get("kind") == "person"


async def owners_among(cache: UnifiedCache, prefixes: list[str]) -> set[str]:
    """The prefixes among ``prefixes`` that are the owner (see ``is_owner``), in one read."""
    keyed = [p for p in prefixes if p != LOOPBACK_PREFIX]
    found = await cache.list_person_key_prefixes(keyed)
    return found | ({LOOPBACK_PREFIX} & set(prefixes))


def parse_mentions(
    body: str, members: dict[str, str], *, also: dict[str, str] | None = None
) -> Mentions:
    """The agents ``body`` tags by display name (case-insensitive, longest name first), or all.

    ``members`` maps each agent prefix to its display name; ``also`` adds a second name for some
    (as a prompt showed it). Each tag goes to one agent, the longest name of either kind.
    """
    names = [*members.items(), *(also or {}).items()]
    by_length = sorted(names, key=lambda m: len(m[1]), reverse=True)
    found: list[str] = []
    for start in _TAG_START.finditer(body):
        rest = body[start.end() :].casefold()
        if _is_word(rest, _ALL):
            return "all"
        for prefix, name in by_length:
            if _is_word(rest, name.casefold()):
                if prefix not in found:
                    found.append(prefix)
                break
    return found or None


def _is_word(text: str, word: str) -> bool:
    if not word or not text.startswith(word):
        return False
    after = text[len(word) : len(word) + 1]
    return not after or not (after.isalnum() or after == "_")


def resolve_recipients(
    members: list[str], *, mentions: Mentions, reply_to_author: str | None
) -> list[str]:
    """Tagged agents; with no tag, the replied message's agent author, else every agent."""
    if isinstance(mentions, list):
        return [m for m in members if m in mentions]
    if mentions is None and reply_to_author is not None and reply_to_author in members:
        return [reply_to_author]
    return list(members)


async def _chat_answered(
    cache: UnifiedCache, reply_to: str, sender: str, recipient: str
) -> str | None:
    """The chat of the message being answered when both writers are in it; a message from a
    chat the sender never saw is refused later as not found."""
    answered = await cache.agents.get_chat_row(reply_to)
    if answered is None or answered.chat_id is None:
        return None
    members = await _member_prefixes(cache, answered.chat_id)
    owners = await owners_among(cache, [sender, recipient])
    if all(p in members or p in owners for p in (sender, recipient)):
        return answered.chat_id
    return None


async def chat_for_send(
    cache: UnifiedCache,
    *,
    sender: str,
    recipient: str,
    chat_id: str | None,
    reply_to: str | None = None,
) -> StoredChat | None:
    """The chat a message from ``sender`` to ``recipient`` belongs to; None between two people.

    A named chat must hold both (the owner is in every chat). Without one: the chat of the
    message it answers, else the chat of the sender's running turn when the recipient is in it
    (an agent answering in several conversations at once must name one), else the agent's
    latest direct conversation with the owner, else the two agents' pair chat (created in
    Approve each).
    """
    sender_owner = await is_owner(cache, sender)
    recipient_owner = await is_owner(cache, recipient)
    if sender_owner and recipient_owner:
        if chat_id is not None:
            raise ValidationError(field="chat", reason="messages between people have no chat")
        return None
    if chat_id is None and reply_to is not None:
        chat_id = await _chat_answered(cache, reply_to, sender, recipient)
    if chat_id is not None:
        return await _named_chat(cache, chat_id, sender, recipient)
    if sender_owner:
        return await _direct(cache, recipient)
    turn_chats = [
        c for c in await cache.agents.get_current_turn_chats(sender)
        if recipient_owner or recipient in await _member_prefixes(cache, c)
    ]  # fmt: skip
    if len(turn_chats) > 1:
        raise ValidationError(
            field="chat",
            reason="you are answering in several conversations; name the chat to send to",
        )
    if turn_chats:
        chat = await cache.agents.get_chat(turn_chats[0])
        if chat is not None:
            return chat
    if recipient_owner:
        return await _direct(cache, sender)
    now = datetime.now(UTC).isoformat()
    return await cache.agents.ensure_pair_chat(sender, recipient, mode=NEW_PAIR_CHAT_MODE, now=now)


async def _direct(cache: UnifiedCache, agent: str) -> StoredChat:
    """The agent's latest conversation with the owner, its first one made on first use."""
    latest = await cache.agents.get_latest_direct_conversation(agent)
    if latest is not None:
        return latest
    return await cache.agents.ensure_direct_chat(agent, now=datetime.now(UTC).isoformat())


async def _named_chat(cache: UnifiedCache, chat_id: str, sender: str, recipient: str) -> StoredChat:
    chat = await cache.agents.get_chat(chat_id)
    if chat is None:
        raise NotFoundError(f"chat not found: {chat_id}")
    members = await _member_prefixes(cache, chat_id)
    for prefix in (sender, recipient):
        if prefix not in members and not await is_owner(cache, prefix):
            raise ValidationError(
                field="chat", reason=f"{prefix!r} is not in chat {chat_id!r}; leave chat out"
            )
    return chat


async def _member_prefixes(cache: UnifiedCache, chat_id: str) -> set[str]:
    return {m.prefix for m in await cache.agents.list_chat_members(chat_id)}


async def hold_for(
    cache: UnifiedCache, chat: StoredChat | None, *, sender: str, recipient: str, hop: int = 0
) -> str | None:
    """``approval`` for an agent's message to another agent in an Approve-each chat, or in any
    chat once agents have answered each other more than ``MAX_HOPS`` times."""
    if chat is None or (chat.mode != "approve" and hop <= MAX_HOPS):
        return None
    if await is_owner(cache, sender) or await is_owner(cache, recipient):
        return None
    return "approval"


def hop_after(answered: StoredChatMessage | None, *, sender_is_owner: bool) -> int:
    """The hop of a message answering ``answered``: the person's messages, and one that answers
    nothing, start at 0."""
    if sender_is_owner or answered is None:
        return 0
    return answered.hop + 1


async def delivery_status(cache: UnifiedCache, sent: SentPost) -> DeliveryStatus:
    """What the sender is told: held for the owner, waiting out a recipient's usage limit, queued
    behind a turn, or delivered."""
    if sent.held == "approval":
        return "waiting_for_approval"
    to = [m.to_prefix for m in sent.messages]
    if await cache.agents.find_limited_prefixes(to):
        return "waiting_for_usage_limit"
    if await cache.agents.find_working_prefixes(to):
        return "queued"
    return "delivered"


__all__ = [
    "LOOPBACK_PREFIX",
    "MAX_HOPS",
    "NEW_PAIR_CHAT_MODE",
    "DeliveryStatus",
    "Mentions",
    "chat_for_send",
    "delivery_status",
    "hold_for",
    "hop_after",
    "is_owner",
    "parse_mentions",
    "resolve_recipients",
]
