"""Activity HTML page — chronological item-event stream + live SSE tail.

Server-side render seeds the last N item events via ``recent_activity``;
the client tails ``/api/events`` (SSE) to prepend new events at the top.
Aggregator-only — the same live event stream Console + Agents subscribe to.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from veloce import APIRouter, Depends, Request, Response

from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.guards import require_aggregator

router = APIRouter(tags=["activity"])


_INITIAL_LIMIT = 100


@router.get("/activity")
async def activity_page(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
    kind: str | None = None,
    source: str | None = None,
) -> Response:
    """Chronological event stream page."""
    agg = require_aggregator(svc, what="activity_page")
    events = await agg.recent_activity(limit=_INITIAL_LIMIT)
    if kind:
        events = [e for e in events if e.kind == kind]
    rows = [
        {
            "kind": e.kind,
            "item_id": str(e.item_id),
            "title": e.title,
            "occurred_at": e.occurred_at.isoformat(),
            "occurred_short": e.occurred_at.strftime("%H:%M:%S"),
            "occurred_date": e.occurred_at.strftime("%Y-%m-%d"),
            "actor": e.actor or "",
        }
        for e in events
    ]
    resp: Response = request.app.state.templates.TemplateResponse(
        "activity.html",
        {
            "view_title": "Activity",
            "rows": rows,
            "row_count": len(rows),
            "kind_filter": kind or "",
            "source_filter": source or "",
            "now_iso": datetime.now(UTC).isoformat(),
        },
    )
    return resp


__all__ = ["router"]
