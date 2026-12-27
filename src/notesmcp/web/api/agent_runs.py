"""Runs of the automations that ask an agent: the Runs tab, one run, Run and Skip, and what one
automation did.

For a person's admin key (HTTP only, never MCP tools): an agent never starts its own runs.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from veloce import APIRouter, Query, Request

from notesmcp.services import automation_agent_runs as service
from notesmcp.services import automation_run_views as views
from notesmcp.web import state as app_state
from notesmcp.web.deps import Agg, get_wake, needs_person, needs_scope
from notesmcp.web.schemas import (
    AutomationAgentRunPageResponse,
    AutomationOverviewResponse,
    AutomationRunsViewResponse,
)

router = APIRouter(prefix="/agent-runs", tags=["automations"])
ui_router = APIRouter(tags=["automations"])
_PERSON = needs_person("manage automations")


async def _page(request: Request, agg: Agg, run_id: str) -> AutomationAgentRunPageResponse:
    page = await views.run_page(agg, app_state.agent_supervisor(request.app), run_id)
    return AutomationAgentRunPageResponse.model_validate(asdict(page))


@router.post("/{run_id}/start", dependencies=[needs_scope("admin"), _PERSON])
async def agent_run_start(
    request: Request, agg: Agg, run_id: str
) -> AutomationAgentRunPageResponse:
    """Run what waits for you: it starts now, or as soon as its automation's limits allow.
    409 when it no longer waits."""
    sup = app_state.agent_supervisor(request.app)
    await service.approve_run(agg, get_wake(request), sup, run_id)
    return await _page(request, agg, run_id)


@router.post("/{run_id}/skip", dependencies=[needs_scope("admin"), _PERSON])
async def agent_run_skip(request: Request, agg: Agg, run_id: str) -> AutomationAgentRunPageResponse:
    """Skip a run that has not started; 409 once it has."""
    await service.skip_run(agg, run_id)
    return await _page(request, agg, run_id)


@router.post("/{run_id}/again", dependencies=[needs_scope("admin"), _PERSON])
async def agent_run_again(
    request: Request, agg: Agg, run_id: str
) -> AutomationAgentRunPageResponse:
    """Run a failed or stopped run again: answers the new run, told the same and under the same
    limits. 409 when it did not fail, or what it was about was deleted."""
    sup = app_state.agent_supervisor(request.app)
    again = await service.run_again(agg, get_wake(request), sup, run_id)
    return await _page(request, agg, again)


@ui_router.get("/agent-runs/view", dependencies=[needs_scope("admin"), _PERSON])
async def agent_runs_view(
    request: Request, agg: Agg, automation_id: Annotated[str | None, Query()] = None
) -> AutomationRunsViewResponse:
    """The Runs tab: each automation's newest runs (or all kept ones of one automation)."""
    sup = app_state.agent_supervisor(request.app)
    found = await views.runs_view(agg, sup, automation_id=automation_id)
    return AutomationRunsViewResponse.model_validate(asdict(found))


@ui_router.get("/agent-runs/{run_id}/view", dependencies=[needs_scope("admin"), _PERSON])
async def agent_run_view(request: Request, agg: Agg, run_id: str) -> AutomationAgentRunPageResponse:
    """One run with what its agent is told, before or after it started."""
    return await _page(request, agg, run_id)


@ui_router.get("/automations/{automation_id}/view", dependencies=[needs_scope("admin"), _PERSON])
async def automation_overview(
    request: Request, agg: Agg, automation_id: str
) -> AutomationOverviewResponse:
    """What an automation that asks an agent did over the last 14 days."""
    sup = app_state.agent_supervisor(request.app)
    found = await views.overview(agg, sup, automation_id)
    return AutomationOverviewResponse.model_validate(asdict(found))


ui_routers = (ui_router,)

__all__ = ["router", "ui_router", "ui_routers"]
