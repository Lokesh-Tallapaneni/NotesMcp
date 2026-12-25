"""The Agents and Groups pages: each agent or group, its conversations and what they use.

Built on the chat list (``agent_chat_views.list_chats``), so a conversation reads the same
here as in an open chat; adds which conversations run now, which wait for room under the
agent's limit, and the CPU and memory of each running one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.conversation_limits import ConversationLimits, read_limits
from notesmcp.services import agent_chat_views as chats
from notesmcp.services._agent_reads import require_group, require_managed_agent
from notesmcp.services.agent_chat_access import (
    Agents,
    MemberView,
    members_title,
    require_sees_chats,
)
from notesmcp.services.agent_chat_search import conversation_title
from notesmcp.services.agent_chat_views import ChatSummary, HeldView
from notesmcp.services.agent_conversations import can_remember

if TYPE_CHECKING:
    from collections.abc import Iterable

    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.agent_sessions.usage import Reading
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache import StoredGroup, StoredManagedAgent


@dataclass(frozen=True, slots=True)
class Usage:
    cpu_percent: float
    memory_bytes: int


@dataclass(frozen=True, slots=True)
class ConversationRow:
    chat: ChatSummary
    # Its name in the list: its own, "First conversation" or "New conversation".
    title: str
    # An agent of it has a session open for it now.
    running: bool
    # A message waits while the agent already runs as many conversations as it may.
    waiting_for_room: bool
    usage: Usage | None


@dataclass(frozen=True, slots=True)
class AgentRow:
    agent: MemberView
    runtime_label: str
    # Its conversations with the person and with other agents (not archived).
    conversations: int
    running: int
    waiting: int
    unread: bool
    last_activity_at: str | None
    preview: str | None
    can_remember: bool
    usage: Usage | None


@dataclass(frozen=True, slots=True)
class AgentsView:
    agents: list[AgentRow]
    # Every agent message waiting for the person, oldest first.
    held: list[HeldView]
    limits: ConversationLimits
    usage: Usage | None
    # Chats under no agent this server runs and in no group (removed agents, outside sessions).
    others: list[ChatSummary]


@dataclass(frozen=True, slots=True)
class AgentPage:
    agent: AgentRow
    conversations: list[ConversationRow]
    archived: list[ChatSummary]
    # The conversation a new one started remembering copies, by its name; None when there is none.
    remember_from: str | None


@dataclass(frozen=True, slots=True)
class GroupRow:
    id: str
    name: str
    mode: str
    archived: bool
    members: list[MemberView]
    conversations: int
    running: int
    waiting: int
    unread: bool
    last_activity_at: str | None
    preview: str | None
    preview_author: str | None
    # Members whose runtime can carry an earlier conversation into a new one.
    remembers: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class GroupsView:
    groups: list[GroupRow]
    archived: list[GroupRow]


@dataclass(frozen=True, slots=True)
class GroupPage:
    group: GroupRow
    conversations: list[ConversationRow]
    archived: list[ChatSummary]


class _Live:
    """What the supervisor knows now: running conversations, held-back ones, readings."""

    def __init__(self, sup: Supervisor | None) -> None:
        self._sup = sup
        self.usage: dict[str, dict[str, Reading]] = sup.usage() if sup is not None else {}

    def running(self, agent_id: str | None) -> set[str]:
        if self._sup is None or agent_id is None:
            return set()
        return {chat for chat, _ in self._sup.running_conversations(agent_id)}

    def held_back(self, agent_id: str | None) -> frozenset[str]:
        if self._sup is None or agent_id is None:
            return frozenset()
        return self._sup.held_back(agent_id)

    def row(self, chat: ChatSummary, owner: str = "") -> ConversationRow:
        ids = [m.agent_id for m in chat.members if m.agent_id is not None]
        readings = [self.usage[a][chat.id] for a in ids if chat.id in self.usage.get(a, {})]
        untitled = members_title(chat.id, chat.members)
        return ConversationRow(
            chat=chat,
            title=conversation_title(chat, chat.title, owner=owner, untitled=untitled),
            running=any(chat.id in self.running(a) for a in ids),
            waiting_for_room=any(chat.id in self.held_back(a) for a in ids),
            usage=_sum(readings),
        )

    def of_agent(self, agent_id: str) -> Usage | None:
        return _sum(list(self.usage.get(agent_id, {}).values()))

    def total(self) -> Usage | None:
        return _sum([r for chats_ in self.usage.values() for r in chats_.values()])


def _sum(readings: list[Reading]) -> Usage | None:
    if not readings:
        return None
    return Usage(
        cpu_percent=round(sum(r.cpu_percent for r in readings), 1),
        memory_bytes=sum(r.memory_bytes for r in readings),
    )


def _with(chat: ChatSummary, prefix: str) -> bool:
    return chat.kind in ("direct", "pair") and any(m.prefix == prefix for m in chat.members)


def _agent_row(
    member: MemberView,
    row: StoredManagedAgent,
    convs: list[ChatSummary],
    live: _Live,
    count: int | None = None,
) -> AgentRow:
    """``convs`` are the chats it shows from; ``count``, when given, is how many it has in all
    (the list holds only the latest chats)."""
    latest = max(convs, key=lambda c: c.last_activity_at or "", default=None)
    return AgentRow(
        agent=member,
        runtime_label=runtime_registry.label(row.runtime),
        conversations=len(convs) if count is None else max(count, len(convs)),
        running=len(live.running(row.id)),
        waiting=sum(c.waiting + (1 if c.asking else 0) for c in convs),
        unread=any(c.unread for c in convs),
        last_activity_at=latest.last_activity_at if latest else None,
        preview=latest.preview if latest else None,
        can_remember=can_remember(row),
        usage=live.of_agent(row.id),
    )


async def agents_view(agg: AggregatorService, sup: Supervisor | None) -> AgentsView:
    """Each agent this server runs, with how many conversations it has and runs."""
    require_sees_chats()
    cache = agg.cache
    agents = await Agents.load(cache)
    found = await chats.list_chats(agg, sup, agents=agents, with_archived=False)
    every = [*found.recent, *found.older]
    live = _Live(sup)
    members = chats.managed_members(agents)
    counts, _ = await cache.agents.count_conversations()
    rows = [
        _agent_row(
            m,
            agents.managed[m.prefix],
            [c for c in every if _with(c, m.prefix)],
            live,
            counts.get(m.prefix),
        )
        for m in members
    ]
    others = [
        c for c in every if c.kind != "group" and not any(_with(c, m.prefix) for m in members)
    ]
    return AgentsView(
        agents=rows,
        held=found.held,
        limits=await read_limits(cache),
        usage=live.total(),
        others=others,
    )


async def agent_view(agg: AggregatorService, sup: Supervisor | None, agent_id: str) -> AgentPage:
    """One agent: its conversations, the latest activity first, then the archived ones."""
    require_sees_chats()
    cache = agg.cache
    row = await require_managed_agent(cache, agent_id)
    agents = await Agents.load(cache)
    mine, archived = await chats.member_conversations(
        agg, sup, row.key_prefix, row.name, agents=agents
    )
    mine.sort(key=lambda c: c.last_activity_at or "", reverse=True)
    live = _Live(sup)
    return AgentPage(
        agent=_agent_row(agents.member(row.key_prefix, row.name), row, mine, live),
        conversations=[live.row(c, row.name) for c in mine],
        archived=archived,
        remember_from=await _remember_from(agg, row, [*mine, *archived], live),
    )


async def _remember_from(
    agg: AggregatorService, row: StoredManagedAgent, shown: list[ChatSummary], live: _Live
) -> str | None:
    """The name of the conversation whose session a remembering start copies (it may be
    archived, or a group's); None when the agent cannot copy one or has none saved."""
    if not can_remember(row):
        return None
    latest = await agg.cache.agents.get_latest_chat_session(row.id)
    if latest is None:
        return None
    chat = next((c for c in shown if c.id == latest.chat_id), None)
    if chat is None:
        chat = await chats.get_chat_summary(agg, latest.chat_id)
    return live.row(chat, row.name).title


def _group_row(
    group: StoredGroup,
    convs: list[ChatSummary],
    members: dict[str, MemberView],
    managed: dict[str, StoredManagedAgent],
    live: _Live,
    count: int | None = None,
) -> GroupRow:
    latest = max(convs, key=lambda c: c.last_activity_at or "", default=None)
    return GroupRow(
        id=group.id,
        name=group.name,
        mode=group.mode,
        archived=group.archived_at is not None,
        members=[members[p] for p in group.members if p in members],
        conversations=len(convs) if count is None else max(count, len(convs)),
        running=sum(1 for c in convs if live.row(c).running),
        waiting=sum(c.waiting + (1 if c.asking else 0) for c in convs),
        unread=any(c.unread for c in convs),
        last_activity_at=latest.last_activity_at if latest else group.created_at,
        preview=latest.preview if latest else None,
        preview_author=latest.preview_author if latest else None,
        remembers=sorted(
            managed[p].name for p in group.members if p in managed and can_remember(managed[p])
        ),
    )


def _member_views(shown: Iterable[ChatSummary], agents: Agents) -> dict[str, MemberView]:
    """Each member as its chats show it; the agents this server runs as they are now."""
    members = {m.prefix: m for c in shown for m in c.members}
    members.update({m.prefix: m for m in chats.managed_members(agents)})
    return members


def _group_rows(
    groups: list[StoredGroup],
    every: list[ChatSummary],
    members: dict[str, MemberView],
    agents: Agents,
    live: _Live,
    counts: dict[str, int],
) -> list[GroupRow]:
    rows = [
        _group_row(
            g,
            [c for c in every if c.group_id == g.id],
            members,
            agents.managed,
            live,
            counts.get(g.id, 0),
        )
        for g in groups
    ]
    rows.sort(key=lambda g: g.last_activity_at or "", reverse=True)
    return rows


async def groups_view(agg: AggregatorService, sup: Supervisor | None) -> GroupsView:
    """Every group, the latest activity first, then the archived ones."""
    require_sees_chats()
    cache = agg.cache
    agents = await Agents.load(cache)
    found = await chats.list_chats(agg, sup, agents=agents)
    every = [*found.recent, *found.older]
    members = _member_views([*every, *found.archived], agents)
    live = _Live(sup)
    _, counts = await cache.agents.count_conversations()
    active = await cache.agents.list_agent_groups(archived=False)
    archived = await cache.agents.list_agent_groups(archived=True)
    return GroupsView(
        groups=_group_rows(active, every, members, agents, live, counts),
        archived=_group_rows(archived, every, members, agents, live, counts),
    )


async def group_view(agg: AggregatorService, sup: Supervisor | None, group_id: str) -> GroupPage:
    """One group: its conversations, the latest activity first, then the archived ones."""
    require_sees_chats()
    cache = agg.cache
    group = await require_group(cache, group_id)
    agents = await Agents.load(cache)
    # Every conversation of the group, not only those among the list's latest chats.
    convs, archived = await chats.group_conversations(agg, sup, group_id, agents=agents)
    convs.sort(key=lambda c: c.last_activity_at or "", reverse=True)
    live = _Live(sup)
    members = _member_views([*convs, *archived], agents)
    return GroupPage(
        group=_group_row(group, convs, members, agents.managed, live),
        conversations=[live.row(c, group.name) for c in convs],
        archived=archived,
    )
