"""Agents and groups with their conversations, on the Agents page and the phone."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.agent_chats import (
    AgentChatMemberResponse,
    AgentChatResponse,
    AgentHeldMessageResponse,
)
from notesmcp.web.schemas.common import PageFields


class AgentUsageResponse(WireModel):
    # Percent of one CPU core, summed over the process tree (above 100 on several cores).
    cpu_percent: float
    memory_bytes: int


class AgentConversationRowResponse(WireModel):
    chat: AgentChatResponse
    # Its name in the list: its own, "First conversation" or "New conversation".
    title: str
    running: bool
    # Waits while the agent already runs as many conversations as it may.
    waiting_for_room: bool
    usage: AgentUsageResponse | None


class AgentRowResponse(WireModel):
    agent: AgentChatMemberResponse
    runtime_label: str
    conversations: int
    running: int
    waiting: int
    unread: bool
    last_activity_at: str | None
    preview: str | None
    can_remember: bool
    usage: AgentUsageResponse | None


class AgentConversationLimitsResponse(WireModel):
    idle_minutes: int
    at_once: int


class AgentsViewResponse(WireModel):
    agents: list[AgentRowResponse]
    held: list[AgentHeldMessageResponse]
    limits: AgentConversationLimitsResponse
    usage: AgentUsageResponse | None
    others: list[AgentChatResponse]


class AgentPageResponse(WireModel):
    agent: AgentRowResponse
    conversations: list[AgentConversationRowResponse]
    archived: list[AgentChatResponse]
    # The conversation a remembering start copies, by its name; null when there is none.
    remember_from: str | None


class AgentGroupRowResponse(WireModel):
    id: str
    name: str
    mode: str
    archived: bool
    members: list[AgentChatMemberResponse]
    conversations: int
    running: int
    waiting: int
    unread: bool
    last_activity_at: str | None
    preview: str | None
    preview_author: str | None
    # Members whose runtime can carry an earlier conversation into a new one.
    remembers: list[str]


class AgentGroupsViewResponse(WireModel):
    groups: list[AgentGroupRowResponse]
    archived: list[AgentGroupRowResponse]


class AgentGroupPageResponse(WireModel):
    group: AgentGroupRowResponse
    conversations: list[AgentConversationRowResponse]
    archived: list[AgentChatResponse]


class AgentGroupResponse(WireModel):
    id: str
    name: str
    mode: str
    archived: bool
    members: list[str]


class AgentGroupsResponse(PageFields):
    # By name; the whole list in one page.
    items: list[AgentGroupResponse]


class AgentGroupCreatedResponse(WireModel):
    group: AgentGroupResponse
    # The group's first conversation, which the person lands in.
    chat: AgentChatResponse


class AgentNewConversationResponse(WireModel):
    chat: AgentChatResponse
    # Members that start fresh although remembering was asked.
    fresh: list[str]


class AgentUsageConversationResponse(WireModel):
    chat: str
    cpu_percent: float
    memory_bytes: int


class AgentUsageAgentResponse(WireModel):
    agent: str
    cpu_percent: float
    memory_bytes: int
    conversations: list[AgentUsageConversationResponse]


class AgentUsageListResponse(WireModel):
    agents: list[AgentUsageAgentResponse]
