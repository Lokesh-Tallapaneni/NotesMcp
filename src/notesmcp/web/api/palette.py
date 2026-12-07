"""Command-palette feed (⌘K): jump to a page, project, tag or item."""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.services.palette import palette_entries
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import PaletteResponse

router = APIRouter(prefix="/palette", tags=["palette"])


@router.get("")
async def api_cmdk(
    svc: Agg,
    q: str = "",
) -> PaletteResponse:
    """Command palette feed: ``{items: [{kind, label, sub, href, id?}, ...]}``, at most 30."""
    return PaletteResponse.model_validate({"items": await palette_entries(svc, q)})


routers = ()
ui_routers = (router,)

__all__ = ["router", "routers", "ui_routers"]
