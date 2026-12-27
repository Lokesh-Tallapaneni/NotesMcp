"""Reads the agent services share, on the cache they already hold.

Package-internal (the agent services' public functions take ``agg``, guarded by
tests/services/test_service_layer.py): the names of a chat's members, the agent of a direct chat
nothing was said in yet, a required agent or group, and what an idle agent waits for.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final

from notesmcp.agent_sessions.managed import ANSWER_WINDOW
from notesmcp.agents import chat_routing
from notesmcp.core.errors import NotFoundError

if TYPE_CHECKING:
    from notesmcp.cache import StoredGroup, StoredManagedAgent
    from notesmcp.cache.unified import UnifiedCache

DIRECT_PREFIX: Final = "direct:"

STATE_TEXT: Final[dict[str, str]] = {
    "stopped": "Stopped",
    "starting": "Starting",
    "idle": "Running",
    "working": "Answering a message",
    "failed": "Stopped after an error",
    "limited": "Usage limit",
}


@dataclass(frozen=True, slots=True)
class ChatAsking:
    """An agent in the chat waiting for the person's Allow or Deny on a tool call."""

    # Answered at /agent-chats/{chat}/asks/{id}, so a phone can answer from its notification.
    id: str
    author: str
    label: str
    at: str


async def is_agent(cache: UnifiedCache, prefix: str) -> bool:
    """A registered agent, not the person's own key."""
    if await cache.agents.get_agent(prefix) is None:
        return False
    return not await chat_routing.is_owner(cache, prefix)


async def member_names(cache: UnifiedCache, chat_id: str) -> dict[str, str]:
    """Each agent in the chat, prefix to display name (the prefix when it never registered)."""
    return (await member_names_of_chats(cache, [chat_id]))[chat_id]


async def member_names_of_chats(
    cache: UnifiedCache, chat_ids: Sequence[str]
) -> dict[str, dict[str, str]]:
    """:func:`member_names` for many chats, in two reads."""
    members = await cache.agents.list_members_of_chats(chat_ids)
    prefixes = sorted({p for listed in members.values() for p in listed})
    registered = await cache.agents.list_agent_names(prefixes)
    return {c: {p: registered.get(p, p) for p in listed} for c, listed in members.items()}


async def unstarted_direct_agent(cache: UnifiedCache, chat_id: str) -> str | None:
    """The agent of a direct chat nothing was said in yet, or None."""
    prefix = chat_id.removeprefix(DIRECT_PREFIX)
    if not chat_id.startswith(DIRECT_PREFIX) or not await is_agent(cache, prefix):
        return None
    return prefix


async def require_managed_agent(cache: UnifiedCache, agent_id: str) -> StoredManagedAgent:
    """The managed agent with this id; ``NotFoundError`` when there is none."""
    row = await cache.agents.get_managed_agent(agent_id)
    if row is None:
        raise NotFoundError(f"managed agent not found: {agent_id}")
    return row


async def require_group(cache: UnifiedCache, group_id: str) -> StoredGroup:
    """The agent group with this id; ``NotFoundError`` when there is none."""
    group = await cache.agents.get_agent_group(group_id)
    if group is None:
        raise NotFoundError(f"agent group not found: {group_id}")
    return group


def _waiting_for(held: int, agents: Sequence[str], names: dict[str, str]) -> str | None:
    if held:
        return f"Waiting for approval of {held} message{'s' if held != 1 else ''}"
    if not agents:
        return None
    named = [names.get(p, p) for p in agents]
    if len(named) > 2:
        return f"Waiting for {named[0]} and {len(named) - 1} others"
    return "Waiting for " + " and ".join(named)


async def waiting_texts(
    cache: UnifiedCache, prefixes: Sequence[str], *, now: datetime
) -> dict[str, str]:
    """What each idle agent among ``prefixes`` waits for: the person's approval of its messages,
    else the agents it asked something in the last ANSWER_WINDOW that have not written back.
    Agents waiting for nothing are left out; a fixed number of reads however many agents."""
    held = await cache.agents.count_held_from(prefixes)
    asked = await cache.agents.list_open_question_recipients(
        [p for p in prefixes if not held.get(p)], since=(now - ANSWER_WINDOW).isoformat()
    )
    owners = await chat_routing.owners_among(cache, list({p for r in asked.values() for p in r}))
    agents = {a: [p for p in r if p not in owners] for a, r in asked.items()}
    names = await cache.agents.list_agent_names(list({p for r in agents.values() for p in r}))
    texts = {p: _waiting_for(held.get(p, 0), agents.get(p, []), names) for p in prefixes}
    return {p: t for p, t in texts.items() if t is not None}


async def waiting_text(cache: UnifiedCache, prefix: str, *, now: datetime) -> str | None:
    """What one idle agent waits for (see :func:`waiting_texts`); None for nothing."""
    return (await waiting_texts(cache, [prefix], now=now)).get(prefix)
