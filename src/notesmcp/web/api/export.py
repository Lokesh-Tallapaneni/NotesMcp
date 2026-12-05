"""The JSON export of the workspace (HTTP-only; the Settings Data pane links to it)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from veloce import APIRouter, Depends, StreamingResponse

from notesmcp.aggregator import AggregatorService
from notesmcp.services import export as service
from notesmcp.web.deps import get_aggregator, needs_scope

router = APIRouter(prefix="/export", tags=["data"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("", dependencies=[needs_scope("read")])
async def export_everything(agg: _Agg) -> StreamingResponse:
    """The workspace as one JSON download (read scope), read at one point in time and streamed.

    Items, projects, tags, dependencies, links, pins, priorities, assignees, project updates,
    saved views, plans, repeat rules, project targets, attachment metadata, agent rules, record
    types with their versions, records and record-to-item links; ``export_version`` is 2.
    Attached files are not included: copy the attachments folder (each entry's ``stored_name``).
    """
    chunks = service.export_chunks(agg)
    first = await anext(chunks)  # a failure before the first piece is a plain error response

    async def stream() -> AsyncIterator[bytes]:
        try:
            yield first
            async for chunk in chunks:
                yield chunk
        finally:
            await chunks.aclose()  # a dropped download releases the read snapshot now

    return StreamingResponse(
        stream(),
        content_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{service.export_filename()}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


__all__ = ["router"]
