"""Groups of agents, new conversations, live usage and the conversation limits.

For a person's admin key (HTTP only, never MCP tools); a key fenced to some projects sees none
of it, like the agents themselves. The Agents and Groups pages read the ``/api/ui`` views.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated
from urllib.parse import quote

from veloce import APIRouter, Body, Query, Request

from notesmcp.agent_sessions import conversation_limits
from notesmcp.agent_sessions.usage import usage_payload
from notesmcp.core.models import require_text
from notesmcp.core.paths import API_PREFIX
from notesmcp.services import agent_chat_views as chat_views
from notesmcp.services import agent_chats as chat_service
from notesmcp.services import agent_conversation_views as views
from notesmcp.services import agent_conversations as service
from notesmcp.services.agent_conversations import GroupView, NewConversation
from notesmcp.web import state as app_state
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import (
    Flag,
    get_cache_and_wake,
    get_event_publisher,
    needs_person,
    needs_scope,
)
from notesmcp.web.schemas import (
    AgentChatResponse,
    AgentConversationLimitsResponse,
    AgentGroupCreatedResponse,
    AgentGroupPageResponse,
    AgentGroupResponse,
    AgentGroupsResponse,
    AgentGroupsViewResponse,
    AgentNewConversationResponse,
    AgentPageResponse,
    AgentsViewResponse,
    AgentUsageListResponse,
)

router = APIRouter(tags=["agents"])
ui_router = APIRouter(tags=["agents"])

_PERSON = needs_person("use agent chats")


def _group(group: GroupView) -> AgentGroupResponse:
    return AgentGroupResponse.model_validate(asdict(group))


async def _new(request: Request, made: NewConversation) -> AgentNewConversationResponse:
    cache, _wake = get_cache_and_wake(request)
    summary = await chat_views.get_chat_summary(cache, made.chat.id)
    answer_created()
    return AgentNewConversationResponse(
        chat=AgentChatResponse.model_validate(asdict(summary)), fresh=list(made.fresh)
    )


@router.get("/agent-groups", dependencies=[needs_scope("admin"), _PERSON])
async def agent_groups_list(
    request: Request, archived: Annotated[bool, Query()] = False
) -> AgentGroupsResponse:
    """Every group of agents (or the archived ones), by name."""
    cache, _wake = get_cache_and_wake(request)
    groups = [_group(g) for g in await service.list_groups(cache, archived=archived)]
    return AgentGroupsResponse(items=groups, next_cursor=None, limit=len(groups), total=len(groups))


@router.post("/agent-groups", dependencies=[needs_scope("admin"), _PERSON])
async def agent_groups_create(
    request: Request,
    name: Annotated[str, Body(embed=True)],
    members: Annotated[list[str], Body(embed=True)],
    mode: Annotated[str, Body("approve", embed=True)] = "approve",
) -> AgentGroupCreatedResponse:
    """Make a group of agents, Approve each unless told; answers it and its first conversation."""
    require_text(name, "name")
    cache, _wake = get_cache_and_wake(request)
    chat = await chat_service.create_group(
        cache, name=name, members=members, mode=mode, publish_event=get_event_publisher(request)
    )
    group = await service.get_chat_group(cache, chat.id)
    summary = await chat_views.get_chat_summary(cache, chat.id)
    answer_created(f"{API_PREFIX}/agent-groups/{quote(group.id, safe='')}")
    return AgentGroupCreatedResponse(
        group=_group(group), chat=AgentChatResponse.model_validate(asdict(summary))
    )


@router.patch("/agent-groups/{group_id}", dependencies=[needs_scope("admin"), _PERSON])
async def agent_groups_update(
    request: Request,
    group_id: str,
    name: Annotated[str | None, Body(None, embed=True)] = None,
    members: Annotated[list[str] | None, Body(None, embed=True)] = None,
    mode: Annotated[str | None, Body(None, embed=True)] = None,
    archived: Annotated[Flag, Body(None, embed=True)] = None,
) -> AgentGroupResponse:
    """Rename, change members or mode (every conversation of the group follows), archive."""
    cache, _wake = get_cache_and_wake(request)
    group = await service.change_group(
        cache,
        group_id,
        name=name,
        members=members,
        mode=mode,
        archived=archived,
        publish_event=get_event_publisher(request),
    )
    return _group(group)


@router.post("/agent-groups/{group_id}/conversations", dependencies=[needs_scope("admin"), _PERSON])
async def agent_groups_start_conversation(
    request: Request,
    group_id: str,
    title: Annotated[str | None, Body(None, embed=True)] = None,
    start: Annotated[str, Body("fresh", embed=True)] = "fresh",
) -> AgentNewConversationResponse:
    """A new conversation of the group, fresh or remembering each member's latest one."""
    cache, _wake = get_cache_and_wake(request)
    made = await service.start_group_conversation(
        cache, group_id, title=title, start=start, publish_event=get_event_publisher(request)
    )
    return await _new(request, made)


@router.post(
    "/agents/{agent_id}/conversations",
    dependencies=[needs_scope("admin"), _PERSON],
)
async def agent_sessions_start_conversation(
    request: Request,
    agent_id: str,
    title: Annotated[str | None, Body(None, embed=True)] = None,
    start: Annotated[str, Body("fresh", embed=True)] = "fresh",
) -> AgentNewConversationResponse:
    """A new conversation with the agent, fresh or remembering its latest one."""
    cache, _wake = get_cache_and_wake(request)
    made = await service.start_agent_conversation(
        cache, agent_id, title=title, start=start, publish_event=get_event_publisher(request)
    )
    return await _new(request, made)


@router.get("/agents/usage", dependencies=[needs_scope("admin"), _PERSON])
async def agent_usage_get(request: Request) -> AgentUsageListResponse:
    """CPU and memory of each running conversation; live updates come as ``agent_usage``."""
    sup = app_state.agent_supervisor(request.app)
    usage = sup.usage() if sup is not None else {}
    return AgentUsageListResponse.model_validate({"agents": usage_payload(usage)})


@router.get("/agents/limits", dependencies=[needs_scope("admin"), _PERSON])
async def agent_conversation_limits_get(request: Request) -> AgentConversationLimitsResponse:
    """How many conversations an agent runs at once and how long an idle one keeps running."""
    cache, _wake = get_cache_and_wake(request)
    return AgentConversationLimitsResponse(**asdict(await conversation_limits.read_limits(cache)))


@router.patch("/agents/limits", dependencies=[needs_scope("admin"), _PERSON])
async def agent_conversation_limits_update(
    request: Request,
    idle_minutes: Annotated[int | None, Body(None, embed=True)] = None,
    at_once: Annotated[int | None, Body(None, embed=True)] = None,
) -> AgentConversationLimitsResponse:
    """Change either limit; running agents apply it at once."""
    cache, _wake = get_cache_and_wake(request)
    limits = await conversation_limits.save_limits(
        cache, idle_minutes=idle_minutes, at_once=at_once
    )
    sup = app_state.agent_supervisor(request.app)
    if sup is not None:
        sup.wake_all()
    return AgentConversationLimitsResponse(**asdict(limits))


@ui_router.get("/agents/view", dependencies=[needs_scope("admin"), _PERSON])
async def agents_view(request: Request) -> AgentsViewResponse:
    cache, _wake = get_cache_and_wake(request)
    view = await views.agents_view(cache, app_state.agent_supervisor(request.app))
    return AgentsViewResponse.model_validate(asdict(view))


@ui_router.get("/agents/{agent_id}/view", dependencies=[needs_scope("admin"), _PERSON])
async def agent_page_view(request: Request, agent_id: str) -> AgentPageResponse:
    cache, _wake = get_cache_and_wake(request)
    view = await views.agent_view(cache, app_state.agent_supervisor(request.app), agent_id)
    return AgentPageResponse.model_validate(asdict(view))


@ui_router.get("/agent-groups/view", dependencies=[needs_scope("admin"), _PERSON])
async def agent_groups_view(request: Request) -> AgentGroupsViewResponse:
    cache, _wake = get_cache_and_wake(request)
    view = await views.groups_view(cache, app_state.agent_supervisor(request.app))
    return AgentGroupsViewResponse.model_validate(asdict(view))


@ui_router.get("/agent-groups/{group_id}/view", dependencies=[needs_scope("admin"), _PERSON])
async def agent_group_page_view(request: Request, group_id: str) -> AgentGroupPageResponse:
    cache, _wake = get_cache_and_wake(request)
    view = await views.group_view(cache, app_state.agent_supervisor(request.app), group_id)
    return AgentGroupPageResponse.model_validate(asdict(view))


routers = (router,)
ui_routers = (ui_router,)
