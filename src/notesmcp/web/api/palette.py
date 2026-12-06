"""Command-palette feed (⌘K): jump to a page, project, tag or item."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.services.palette import palette_entries
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import PaletteResponse

router = APIRouter(prefix="/palette", tags=["palette"])


@router.get("")
async def api_cmdk(
    svc: Annotated[WriteService, Depends(get_service)],
    q: str = "",
) -> PaletteResponse:
    """Command palette feed: ``{items: [{kind, label, sub, href, id?}, ...]}``, at most 30."""
    return PaletteResponse.model_validate({"items": await palette_entries(svc, q)})


routers = ()
ui_routers = (router,)

__all__ = ["router", "routers", "ui_routers"]
