"""Groups of agents and new conversations with an agent or a group.

Each conversation is its own session for every agent in it. A new one starts fresh, or with
``remember`` as a copy of the agent's latest session (only where its runtime can copy one).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.conversation_limits import (
    ConversationLimits,
    read_limits,
    save_limits,
)
from notesmcp.agent_sessions.runtime import RuntimeCapability
from notesmcp.agents import messaging
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.services._agent_reads import require_group, require_managed_agent
from notesmcp.services.agent_chats import CHAT_MODES, check_members, check_name

if TYPE_CHECKING:
    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache import StoredChat, StoredGroup, StoredManagedAgent
    from notesmcp.cache.unified import UnifiedCache

Start = Literal["fresh", "remember"]
MAX_TITLE: Final = 80
NOTHING_TO_REMEMBER: Final = "{name} has no earlier conversation to remember yet"
CANNOT_REMEMBER: Final = "{runtime} cannot carry an earlier conversation into a new one"


@dataclass(frozen=True, slots=True)
class GroupView:
    id: str
    name: str
    mode: str
    archived: bool
    members: list[str]


def _view(group: StoredGroup) -> GroupView:
    return GroupView(
        id=group.id,
        name=group.name,
        mode=group.mode,
        archived=group.archived_at is not None,
        members=list(group.members),
    )


async def get_chat_group(agg: AggregatorService, chat_id: str) -> GroupView:
    """The group a conversation belongs to."""
    cache = agg.cache
    group_id = await cache.agents.get_chat_group(chat_id)
    if group_id is None:
        raise NotFoundError(f"conversation {chat_id} is not in a group")
    return _view(await require_group(cache, group_id))


async def list_groups(agg: AggregatorService, *, archived: bool = False) -> list[GroupView]:
    """Every group of agents (or the archived ones), by name."""
    cache = agg.cache
    groups = await cache.agents.list_agent_groups(archived=archived)
    return [_view(g) for g in sorted(groups, key=lambda g: g.name.casefold())]


@dataclass(frozen=True, slots=True)
class NewConversation:
    chat: StoredChat
    # Agents that start fresh although remembering was asked: their runtime cannot copy, or
    # they have no earlier session.
    fresh: tuple[str, ...]


def can_remember(row: StoredManagedAgent) -> bool:
    """Whether the agent's runtime can start a conversation from a copy of an earlier one."""
    spec = runtime_registry.get(row.runtime)
    return spec is not None and RuntimeCapability.FORK in spec.capabilities


def _title(title: str | None) -> str | None:
    if title is None:
        return None
    cleaned = title.strip()
    if len(cleaned) > MAX_TITLE:
        raise ValidationError(field="title", reason=f"a title is at most {MAX_TITLE} characters")
    return cleaned or None


def _start(start: str) -> Start:
    if start == "fresh":
        return "fresh"
    if start == "remember":
        return "remember"
    raise ValidationError(field="start", reason="start is fresh or remember")


async def _remember(cache: UnifiedCache, row: StoredManagedAgent, chat_id: str, now: str) -> bool:
    """Copy the agent's latest session into the chat on its first start; False when it cannot."""
    if not can_remember(row):
        return False
    latest = await cache.agents.get_latest_chat_session(row.id)
    if latest is None:
        return False
    await cache.agents.save_chat_session(row.id, chat_id, latest.session_ref, now=now, fork=True)
    return True


async def start_agent_conversation(
    agg: AggregatorService,
    agent_id: str,
    *,
    title: str | None,
    start: str = "fresh",
    publish_event: messaging.EventPublisher | None = None,
) -> NewConversation:
    """A new conversation between the person and one agent."""
    cache = agg.cache
    row = await require_managed_agent(cache, agent_id)
    how = _start(start)
    cleaned = _title(title)
    latest = None
    if how == "remember":
        if not can_remember(row):
            runtime = runtime_registry.label(row.runtime)
            raise ValidationError(field="start", reason=CANNOT_REMEMBER.format(runtime=runtime))
        latest = await cache.agents.get_latest_chat_session(row.id)
        if latest is None:
            raise ValidationError(field="start", reason=NOTHING_TO_REMEMBER.format(name=row.name))
    now = cache.agents.clock().isoformat()
    async with cache.transaction():
        chat = await cache.agents.create_direct_conversation(row.key_prefix, title=cleaned, now=now)
        if latest is not None:
            await cache.agents.save_chat_session(
                row.id, chat.id, latest.session_ref, now=now, fork=True
            )
        await messaging.announce_chat(cache, publish_event, chat_id=chat.id, change="created")
    return NewConversation(chat=chat, fresh=())


async def start_group_conversation(
    agg: AggregatorService,
    group_id: str,
    *,
    title: str | None,
    start: str = "fresh",
    publish_event: messaging.EventPublisher | None = None,
) -> NewConversation:
    """A new conversation of the group; remembering copies each member's latest session."""
    cache = agg.cache
    group = await require_group(cache, group_id)
    if group.archived_at is not None:
        raise ValidationError(field="group", reason="restore the group to start a conversation")
    how = _start(start)
    cleaned = _title(title)
    now = cache.agents.clock().isoformat()
    fresh: list[str] = []
    async with cache.transaction():
        chat = await cache.agents.create_group_conversation(group_id, title=cleaned, now=now)
        if chat is None:
            raise NotFoundError(f"agent group not found: {group_id}")
        if how == "remember":
            for row in await cache.agents.list_managed_agents():
                if row.key_prefix in group.members and not await _remember(
                    cache, row, chat.id, now
                ):
                    fresh.append(row.name)
        await messaging.announce_chat(cache, publish_event, chat_id=chat.id, change="created")
    return NewConversation(chat=chat, fresh=tuple(sorted(fresh)))


async def change_group(
    agg: AggregatorService,
    group_id: str,
    *,
    name: str | None = None,
    members: list[str] | None = None,
    mode: str | None = None,
    archived: bool | None = None,
    publish_event: messaging.EventPublisher | None = None,
) -> GroupView:
    """Rename, change members or mode (every conversation of the group follows), archive."""
    cache = agg.cache
    if mode is not None and mode not in CHAT_MODES:
        raise ValidationError(field="mode", reason="mode is approve or auto")
    async with cache.transaction():
        await require_group(cache, group_id)
        checked = await check_members(agg, members) if members is not None else None
        now = cache.agents.clock().isoformat()
        group = await cache.agents.update_agent_group(
            group_id,
            name=check_name(name) if name is not None else None,
            mode=mode,
            members=checked,
            archived_at=now if archived else None,
            restore=archived is False,
        )
        if group is None:
            raise NotFoundError(f"agent group not found: {group_id}")
        for chat_id in await cache.agents.list_group_chat_ids(group_id):
            await messaging.announce_chat(cache, publish_event, chat_id=chat_id, change="details")
    return _view(group)


async def get_limits(agg: AggregatorService) -> ConversationLimits:
    """How many conversations an agent runs at once and how long an idle one keeps running."""
    return await read_limits(agg.cache)


async def change_limits(
    agg: AggregatorService,
    sup: Supervisor | None,
    *,
    idle_minutes: int | None,
    at_once: int | None,
) -> ConversationLimits:
    """Change either limit; running agents apply it at once."""
    limits = await save_limits(agg.cache, idle_minutes=idle_minutes, at_once=at_once)
    if sup is not None:
        sup.wake_all()
    return limits
