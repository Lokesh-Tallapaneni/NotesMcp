"""Navigation read model: sidebar badges and per-source status."""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.services import nav as nav_service
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import NavAboutResponse, NavCountsResponse

router = APIRouter(prefix="/nav", tags=["nav"])


@router.get("/counts")
async def api_nav_counts(agg: Agg) -> NavCountsResponse:
    """Sidebar badges and the per-source status list."""
    return NavCountsResponse.model_validate(await nav_service.nav_counts(agg))


@router.get("/about")
async def api_nav_about() -> NavAboutResponse:
    """The newest release and what changed in it, for the one-time "Updated" notice."""
    from notesmcp.whats_new import latest

    release, notes = latest()
    return NavAboutResponse(release=release, notes=notes)


routers = ()
ui_routers = (router,)

__all__ = ["router", "routers", "ui_routers"]
