"""Command-palette feed (⌘K): jump to a page, project, tag or item."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends, JSONResponse, Response

from notesmcp.services.palette import palette_entries
from notesmcp.web.deps import WriteService, get_service

router = APIRouter(prefix="/palette", tags=["palette"])


@router.get("")
async def api_cmdk(
    svc: Annotated[WriteService, Depends(get_service)],
    q: str = "",
) -> Response:
    """Command palette feed: ``{items: [{kind, label, sub, href, id?}, ...]}``, at most 30."""
    return JSONResponse({"items": await palette_entries(svc, q)})


__all__ = ["router"]
