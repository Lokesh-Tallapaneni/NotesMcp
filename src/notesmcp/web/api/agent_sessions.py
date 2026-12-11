"""Managed agent sessions, for a person's admin key (HTTP only, never MCP tools).

Creating, deleting and changing an agent work only on the server's computer; starting, stopping,
restarting, reading turns and resuming a paused thread work from anywhere, the phone included.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from veloce import APIRouter, Body, Query, Request

from notesmcp.core.models import optional_text, require_text
from notesmcp.security.actions import all_action_names
from notesmcp.services import agent_sessions as service
from notesmcp.services.agent_sessions import AgentView
from notesmcp.web import state as app_state
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import (
    Agg,
    is_local_caller,
    needs_local,
    needs_person,
    needs_scope,
)
from notesmcp.web.schemas import (
    AgentPausedThreadResponse,
    AgentRuntimeResponse,
    AgentSessionResponse,
    AgentSessionsResponse,
    AgentTurnResponse,
    AgentTurnsResponse,
)

router = APIRouter(prefix="/agent-sessions", tags=["agents"])

_PERSON = needs_person("manage agent sessions")


def _agent(view: AgentView) -> AgentSessionResponse:
    fields = asdict(view)
    fields["paused"] = [AgentPausedThreadResponse(**p) for p in fields["paused"]]
    return AgentSessionResponse(**fields)


@router.get("", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_list(request: Request, agg: Agg) -> AgentSessionsResponse:
    """Every managed agent with its state, and which runtimes this computer has."""
    sup = app_state.agent_supervisor(request.app)
    local = is_local_caller(request)
    views = await service.list_agents(agg, sup, local=local)
    return AgentSessionsResponse(
        items=[_agent(v) for v in views],
        next_cursor=None,
        limit=len(views),
        total=len(views),
        runtimes=[AgentRuntimeResponse(**asdict(r)) for r in service.runtimes_status()],
        running=sup is not None,
        can_manage=local,
        pair_limit=sup.pair_limit if sup is not None else service.DEFAULT_PAIR_LIMIT,
    )


@router.get("/runtimes", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_runtimes() -> list[AgentRuntimeResponse]:
    """Claude Code, Codex and Hermes Agent, and whether each is installed here."""
    return [AgentRuntimeResponse(**asdict(r)) for r in service.runtimes_status()]


@router.post("", dependencies=[needs_scope("admin"), _PERSON, needs_local("create agents")])
async def agent_sessions_create(
    request: Request,
    agg: Agg,
    name: Annotated[str, Body(embed=True)],
    runtime: Annotated[str, Body(embed=True)],
    workdir: Annotated[str, Body(embed=True)],
    permission_mode: Annotated[str, Body("read-only", embed=True)] = "read-only",
    projects: Annotated[list[str] | None, Body(None, embed=True)] = None,
    model: Annotated[str | None, Body(None, embed=True)] = None,
) -> AgentSessionResponse:
    """Add an agent with its own key, and start it."""
    require_text(name, "name")
    require_text(runtime, "runtime")
    require_text(workdir, "workdir")
    optional_text(model, "model")
    view = await service.create_agent(
        agg,
        app_state.agent_supervisor(request.app),
        name=name,
        runtime=runtime,
        workdir=workdir,
        permission_mode=permission_mode,
        projects=projects or (),
        model=model,
        known_actions=all_action_names(request.app),
    )
    answer_created()
    return _agent(view)


@router.get("/{agent_id}", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_get(request: Request, agg: Agg, agent_id: str) -> AgentSessionResponse:
    """One managed agent."""
    sup = app_state.agent_supervisor(request.app)
    return _agent(await service.get_agent(agg, sup, agent_id, local=is_local_caller(request)))


@router.patch(
    "/{agent_id}", dependencies=[needs_scope("admin"), _PERSON, needs_local("change agents")]
)
async def agent_sessions_update(
    request: Request,
    agg: Agg,
    agent_id: str,
    name: Annotated[str | None, Body(None, embed=True)] = None,
    workdir: Annotated[str | None, Body(None, embed=True)] = None,
    permission_mode: Annotated[str | None, Body(None, embed=True)] = None,
    model: Annotated[str | None, Body(None, embed=True)] = None,
    idle_s: Annotated[int | None, Body(None, embed=True)] = None,
    cap_s: Annotated[int | None, Body(None, embed=True)] = None,
) -> AgentSessionResponse:
    """Change the name, folder, mode, model or time limits; a running agent restarts to use them.

    An empty ``model`` goes back to the runtime's own default.
    """
    for value, field in (
        (name, "name"),
        (workdir, "workdir"),
        (permission_mode, "permission_mode"),
    ):
        optional_text(value, field)
    view = await service.update_agent(
        agg,
        app_state.agent_supervisor(request.app),
        agent_id,
        name=name,
        workdir=workdir,
        permission_mode=permission_mode,
        model=model,
        idle_s=idle_s,
        cap_s=cap_s,
    )
    return _agent(view)


@router.delete(
    "/{agent_id}",
    dependencies=[needs_scope("admin"), _PERSON, needs_local("delete agents")],
    status_code=204,
)
async def agent_sessions_delete(request: Request, agg: Agg, agent_id: str) -> None:
    """Stop the agent and revoke its key; messages sent to it stay unread."""
    await service.delete_agent(agg, app_state.agent_supervisor(request.app), agent_id)


@router.post("/{agent_id}/start", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_start(request: Request, agg: Agg, agent_id: str) -> AgentSessionResponse:
    """Start the agent, and start it with the server from now on."""
    sup = app_state.agent_supervisor(request.app)
    return _agent(await service.start_agent(agg, sup, agent_id))


@router.post("/{agent_id}/stop", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_stop(request: Request, agg: Agg, agent_id: str) -> AgentSessionResponse:
    """Stop the agent until someone starts it; its messages wait unread."""
    sup = app_state.agent_supervisor(request.app)
    return _agent(await service.stop_agent(agg, sup, agent_id))


@router.post("/{agent_id}/restart", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_restart(request: Request, agg: Agg, agent_id: str) -> AgentSessionResponse:
    """Stop and start the agent, resuming its session (also clears a failed state)."""
    sup = app_state.agent_supervisor(request.app)
    return _agent(await service.restart_agent(agg, sup, agent_id))


@router.get("/{agent_id}/turns", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_turns(
    agg: Agg,
    agent_id: str,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=service.MAX_TURNS_PAGE)] = service.TURNS_PAGE,
) -> AgentTurnsResponse:
    """The agent's turns, newest first: who asked, how it ended, and the reply."""
    page = await service.list_turns(agg, agent_id, cursor=cursor, limit=limit)
    return AgentTurnsResponse(
        items=[AgentTurnResponse(**asdict(t)) for t in page.items],
        next_cursor=page.next_cursor,
        limit=limit,
    )


@router.post("/pairs/resume", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_resume_pair(
    request: Request, agg: Agg, pair: Annotated[str, Body(embed=True)]
) -> AgentSessionsResponse:
    """Let a thread paused after too many replies between two agents run again."""
    require_text(pair, "pair")
    await service.resume_pair(agg, app_state.agent_supervisor(request.app), pair)
    return await agent_sessions_list(request, agg)
