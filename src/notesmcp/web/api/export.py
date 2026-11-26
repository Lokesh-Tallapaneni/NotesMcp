"""The JSON export of the workspace (HTTP-only; the Settings Data pane links to it)."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends, StreamingResponse

from notesmcp.aggregator import AggregatorService
from notesmcp.services import export as service
from notesmcp.web.deps import get_aggregator, needs_scope

router = APIRouter(prefix="/export", tags=["data"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("", dependencies=[needs_scope("read")])
async def export_everything(agg: _Agg) -> StreamingResponse:
    """Items, projects, tags, dependencies, links, pins, priorities, assignees, project updates and
    saved views as one JSON download (read scope), streamed a page of items at a time."""
    return StreamingResponse(
        service.export_chunks(agg),
        content_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{service.export_filename()}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


__all__ = ["router"]
