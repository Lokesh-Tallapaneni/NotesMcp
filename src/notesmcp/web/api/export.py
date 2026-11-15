"""A full JSON export of the workspace (HTTP-only; the Settings Data pane links to it)."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.services import export as service
from notesmcp.web.deps import get_aggregator, needs_scope

router = APIRouter(prefix="/export", tags=["data"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("", dependencies=[needs_scope("read")])
async def export_everything(agg: _Agg) -> Response:
    """Items, projects, tags, dependencies and links as one JSON download (read scope)."""
    payload = await service.build_export(agg)
    return Response(
        body=service.export_bytes(payload),
        content_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{service.export_filename()}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


__all__ = ["router"]
