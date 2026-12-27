"""Managed agent sessions, for a person's admin key (HTTP only, never MCP tools).

Changing an agent works only on the server's computer; adding, starting, stopping, restarting and
deleting one, reading turns and resuming a paused thread work from anywhere, the phone included.
An agent that runs any command is added on that computer or by a person signed in to the web pages.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.core.models import optional_text, require_text
from notesmcp.security.actions import all_action_names
from notesmcp.services import agent_folders
from notesmcp.services import agent_sessions as service
from notesmcp.services.agent_sessions import AgentView
from notesmcp.web import state as app_state
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import (
    Agg,
    Flag,
    is_local_caller,
    is_signed_in_page,
    needs_local,
    needs_local_or_signed_in,
    needs_person,
    needs_scope,
    needs_sign_in,
)
from notesmcp.web.schemas import (
    AgentFoldersResponse,
    AgentModelResponse,
    AgentPausedThreadResponse,
    AgentRuntimeResponse,
    AgentRuntimesResponse,
    AgentSessionResponse,
    AgentSessionsResponse,
)

router = APIRouter(prefix="/agents", tags=["agents"])

_PERSON = needs_person("manage agent sessions")


def _agent(view: AgentView) -> AgentSessionResponse:
    fields = asdict(view)
    fields["paused"] = [AgentPausedThreadResponse(**p) for p in fields["paused"]]
    fields["models"] = [AgentModelResponse(**m) for m in fields["models"]]
    return AgentSessionResponse(**fields)


@router.get("", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_list(request: Request, agg: Agg) -> AgentSessionsResponse:
    """Every managed agent with its state, and which runtimes this computer has."""
    sup = app_state.agent_supervisor(request.app)
    local = is_local_caller(request)
    views = await service.list_agents(agg, sup, local=local)
    return AgentSessionsResponse.whole(
        [_agent(v) for v in views],
        runtimes=[AgentRuntimeResponse(**asdict(r)) for r in service.runtimes_status()],
        running=sup is not None,
        can_manage=local,
        pair_limit=sup.pair_limit if sup is not None else service.DEFAULT_PAIR_LIMIT,
        workdir_example=service.workdir_example(),
        full_here=local or await is_signed_in_page(request),
        workdirs=await service.recent_workdirs(agg),
    )


@router.get("/runtimes", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_runtimes() -> AgentRuntimesResponse:
    """Claude Code, Codex, Hermes Agent and OpenCode, and whether each is installed here."""
    found = [AgentRuntimeResponse(**asdict(r)) for r in service.runtimes_status()]
    return AgentRuntimesResponse.whole(found)


@router.get(
    "/folders",
    dependencies=[
        needs_scope("admin"),
        _PERSON,
        needs_local_or_signed_in("browse this computer's folders"),
    ],
)
async def agent_sessions_folders(agg: Agg, path: str | None = None) -> AgentFoldersResponse:
    """The folders in one folder of this computer (the home folder first), to pick an agent's."""
    found = await asyncio.to_thread(agent_folders.list_folders, path, agg.settings)
    return AgentFoldersResponse(**asdict(found))


@router.post(
    "",
    dependencies=[
        needs_scope("admin"),
        _PERSON,
        needs_sign_in("add an agent"),
    ],
)
async def agent_sessions_create(
    request: Request,
    agg: Agg,
    name: Annotated[str, Body(embed=True)],
    runtime: Annotated[str, Body(embed=True)],
    workdir: Annotated[str, Body(embed=True)],
    permission_mode: Annotated[str, Body("read-only", embed=True)] = "read-only",
    projects: Annotated[list[str] | None, Body(None, embed=True)] = None,
    model: Annotated[str | None, Body(None, embed=True)] = None,
    role: Annotated[str | None, Body(None, embed=True)] = None,
    runs_unasked_ok: Annotated[Flag, Body(None, embed=True)] = None,
) -> AgentSessionResponse:
    """Add an agent with its own key, and start it.

    An admin key on another device may add one too, but one that runs any command on this computer
    (full access, or a runtime that never asks before a command) is added only from this computer
    or by a person signed in to the web pages, who confirms it with `runs_unasked_ok`.
    """
    require_text(name, "name")
    require_text(runtime, "runtime")
    require_text(workdir, "workdir")
    optional_text(model, "model")
    optional_text(role, "role")
    try:
        view = await service.create_agent(
            agg,
            app_state.agent_supervisor(request.app),
            name=name,
            runtime=runtime,
            workdir=workdir,
            permission_mode=permission_mode,
            projects=projects or (),
            model=model,
            role=role,
            known_actions=all_action_names(request.app),
            local=is_local_caller(request),
            signed_in=await is_signed_in_page(request),
            runs_unasked_ok=runs_unasked_ok is True,
        )
    finally:
        # An agent that cannot start is stored and removed again: other pages may have seen it.
        _agents_changed(request)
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
    role: Annotated[str | None, Body(None, embed=True)] = None,
    idle_s: Annotated[int | None, Body(None, embed=True)] = None,
    cap_s: Annotated[int | None, Body(None, embed=True)] = None,
    runtime: Annotated[str | None, Body(None, embed=True)] = None,
) -> AgentSessionResponse:
    """Change the name, folder, mode, model, role, time limits or runtime.

    A running agent restarts to use them, except for the role, which every turn reads afresh. An
    empty ``model`` goes back to the runtime's own default; an empty ``role`` removes it. A new
    ``runtime`` starts a new session, and each chat's first turn on it gets the chat's history.
    """
    for value, field in (
        (runtime, "runtime"),
        (name, "name"),
        (workdir, "workdir"),
        (permission_mode, "permission_mode"),
        (role, "role"),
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
        role=role,
        idle_s=idle_s,
        cap_s=cap_s,
        runtime=runtime,
    )
    return _agent(view)


@router.delete(
    "/{agent_id}",
    dependencies=[needs_scope("admin"), _PERSON],
    status_code=204,
)
async def agent_sessions_delete(request: Request, agg: Agg, agent_id: str) -> None:
    """Stop the agent and revoke its key; messages sent to it stay unread.

    Allowed from any device: deleting takes power away, so a person away from this computer can
    stop an agent that misbehaves (changing one stays local, since it can raise the mode).
    """
    try:
        await service.delete_agent(agg, app_state.agent_supervisor(request.app), agent_id)
    finally:
        _agents_changed(request)


def _agents_changed(request: Request) -> None:
    """Whether agents exist decides who a keyless local call is; read it again."""
    store = app_state.settings_store(request)
    if store is not None:
        store.forget_snapshot()


@router.post("/{agent_id}/start", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_start(request: Request, agg: Agg, agent_id: str) -> AgentSessionResponse:
    """Start the agent, and start it with the server from now on."""
    sup = app_state.agent_supervisor(request.app)
    return _agent(await service.start_agent(agg, sup, agent_id))


@router.post("/{agent_id}/stop", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_stop(request: Request, agg: Agg, agent_id: str) -> AgentSessionResponse:
    """Stop the agent until someone starts it or sends it a message in a chat; until then
    messages from other agents wait unread."""
    sup = app_state.agent_supervisor(request.app)
    return _agent(await service.stop_agent(agg, sup, agent_id))


@router.post("/{agent_id}/restart", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_restart(request: Request, agg: Agg, agent_id: str) -> AgentSessionResponse:
    """Stop and start the agent, resuming its session (also clears a failed state)."""
    sup = app_state.agent_supervisor(request.app)
    return _agent(await service.restart_agent(agg, sup, agent_id))


@router.post("/{agent_id}/stop-answer", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_stop_answer(
    request: Request, agg: Agg, agent_id: str
) -> AgentSessionResponse:
    """Stop the answer the agent is writing; what it wrote is kept and nothing is tried again."""
    sup = app_state.agent_supervisor(request.app)
    return _agent(await service.stop_answer(agg, sup, agent_id))


@router.post("/pairs/resume", dependencies=[needs_scope("admin"), _PERSON])
async def agent_sessions_resume_pair(
    request: Request, agg: Agg, pair: Annotated[str, Body(embed=True)]
) -> AgentSessionsResponse:
    """Let a thread paused after too many replies between two agents run again."""
    require_text(pair, "pair")
    await service.resume_pair(agg, app_state.agent_supervisor(request.app), pair)
    return await agent_sessions_list(request, agg)
