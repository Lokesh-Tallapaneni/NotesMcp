"""Navigation read model: sidebar badges and per-source status."""

from __future__ import annotations

from veloce import APIRouter, Request

from notesmcp.security.scope import current_actor
from notesmcp.services import nav as nav_service
from notesmcp.web import state as app_state
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import NavAboutResponse, NavCountsResponse

router = APIRouter(prefix="/nav", tags=["nav"])


@router.get("/counts")
async def api_nav_counts(agg: Agg, request: Request) -> NavCountsResponse:
    """Sidebar badges and the per-source status list."""
    counts = await nav_service.nav_counts(agg, app_state.agent_supervisor(request.app))
    actor = current_actor()
    # The shell is drawn from the last unfenced answer; a fenced key sees part of the workspace.
    if actor is None or actor.fence is None:
        app_state.set_pages_in_use(request.app, counts["pages_in_use"])
    return NavCountsResponse.model_validate(counts)


@router.get("/about")
async def api_nav_about() -> NavAboutResponse:
    """The newest release and what changed in it, for the one-time "Updated" notice."""
    from notesmcp.whats_new import latest

    release, notes = latest()
    return NavAboutResponse(release=release, notes=notes)


routers = ()
ui_routers = (router,)

__all__ = ["router", "routers", "ui_routers"]
