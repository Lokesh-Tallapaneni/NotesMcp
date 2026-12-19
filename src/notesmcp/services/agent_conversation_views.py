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
from notesmcp.core.errors import NotFoundError
from notesmcp.services import agent_chat_views as chats
from notesmcp.services.agent_chat_access import MemberView
from notesmcp.services.agent_chat_search import conversation_title
from notesmcp.services.agent_chat_views import ChatSummary, HeldView
from notesmcp.services.agent_conversations import can_remember

if TYPE_CHECKING:
    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.agent_sessions.usage import Reading
    from notesmcp.cache import StoredGroup, StoredManagedAgent
    from notesmcp.cache.unified import UnifiedCache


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
        untitled = " and ".join(m.name for m in chat.members)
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


async def agents_view(cache: UnifiedCache, sup: Supervisor | None) -> AgentsView:
    """Each agent this server runs, with how many conversations it has and runs."""
    found = await chats.list_chats(cache, sup)
    every = [*found.recent, *found.older]
    rows = {r.key_prefix: r for r in await cache.agents.list_managed_agents()}
    live = _Live(sup)
    members = await chats.managed_members(cache)
    counts, _ = await cache.agents.count_conversations()
    agents = [
        _agent_row(
            m, rows[m.prefix], [c for c in every if _with(c, m.prefix)], live, counts.get(m.prefix)
        )
        for m in members
    ]
    others = [
        c for c in every if c.kind != "group" and not any(_with(c, m.prefix) for m in members)
    ]
    return AgentsView(
        agents=agents,
        held=found.held,
        limits=await read_limits(cache),
        usage=live.total(),
        others=others,
    )


async def agent_view(cache: UnifiedCache, sup: Supervisor | None, agent_id: str) -> AgentPage:
    """One agent: its conversations, the latest activity first, then the archived ones."""
    row = await cache.agents.get_managed_agent(agent_id)
    if row is None:
        raise NotFoundError(f"managed agent not found: {agent_id}")
    mine, archived = await chats.member_conversations(cache, sup, row.key_prefix, row.name)
    mine.sort(key=lambda c: c.last_activity_at or "", reverse=True)
    member = next(m for m in await chats.managed_members(cache) if m.agent_id == agent_id)
    live = _Live(sup)
    return AgentPage(
        agent=_agent_row(member, row, mine, live),
        conversations=[live.row(c, row.name) for c in mine],
        archived=archived,
    )


def _group_row(
    group: StoredGroup,
    convs: list[ChatSummary],
    members: dict[str, MemberView],
    remembers: list[str],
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
        remembers=remembers,
    )


async def _groups(
    cache: UnifiedCache, sup: Supervisor | None, found: chats.ChatList, *, archived: bool
) -> tuple[list[GroupRow], list[ChatSummary], list[ChatSummary], _Live]:
    every = [*found.recent, *found.older]
    managed = {r.key_prefix: r for r in await cache.agents.list_managed_agents()}
    members = {m.prefix: m for c in [*every, *found.archived] for m in c.members}
    members.update({m.prefix: m for m in await chats.managed_members(cache)})
    live = _Live(sup)
    _, counts = await cache.agents.count_conversations()
    rows = []
    for group in await cache.agents.list_agent_groups(archived=archived):
        convs = [c for c in every if c.group_id == group.id]
        remembers = sorted(
            managed[p].name for p in group.members if p in managed and can_remember(managed[p])
        )
        rows.append(_group_row(group, convs, members, remembers, live, counts.get(group.id, 0)))
    rows.sort(key=lambda g: g.last_activity_at or "", reverse=True)
    return rows, every, found.archived, live


async def groups_view(cache: UnifiedCache, sup: Supervisor | None) -> GroupsView:
    """Every group, the latest activity first, then the archived ones."""
    found = await chats.list_chats(cache, sup)
    active, _, _, _ = await _groups(cache, sup, found, archived=False)
    archived, _, _, _ = await _groups(cache, sup, found, archived=True)
    return GroupsView(groups=active, archived=archived)


async def group_view(cache: UnifiedCache, sup: Supervisor | None, group_id: str) -> GroupPage:
    """One group: its conversations, the latest activity first, then the archived ones."""
    group = await cache.agents.get_agent_group(group_id)
    if group is None:
        raise NotFoundError(f"agent group not found: {group_id}")
    found = await chats.list_chats(cache, sup)
    rows, _, _, live = await _groups(cache, sup, found, archived=group.archived_at is not None)
    row = next(r for r in rows if r.id == group_id)
    # Every conversation of the group, not only those among the list's latest chats.
    convs, archived = await chats.group_conversations(cache, sup, group_id)
    convs.sort(key=lambda c: c.last_activity_at or "", reverse=True)
    return GroupPage(
        group=row,
        conversations=[live.row(c, group.name) for c in convs],
        archived=archived,
    )
