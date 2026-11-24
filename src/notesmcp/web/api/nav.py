"""Navigation read model: sidebar badges and per-source status."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import nav as nav_service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/nav", tags=["nav"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/counts")
async def api_nav_counts(agg: _Agg) -> dict[str, Any]:
    """Sidebar badges and the per-source status list."""
    return await nav_service.nav_counts(agg)


@router.get("/about")
async def api_nav_about() -> dict[str, Any]:
    """The newest release and what changed in it, for the one-time "Updated" notice."""
    from notesmcp.whats_new import latest

    release, notes = latest()
    return {"release": release, "notes": notes}


__all__ = ["router"]
