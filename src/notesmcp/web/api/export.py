"""A full JSON export of the workspace (HTTP-only; the Settings Data pane links to it)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any

from veloce import APIRouter, Depends, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.security.scope import require_scope
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/export", tags=["data"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]
_SECRET_FIELDS = {"raw_payload"}


def _clean(row: dict[str, Any]) -> dict[str, Any]:
    """Drop the stored source payload (it can carry upstream tokens' context) from exported rows."""
    return {k: v for k, v in row.items() if k not in _SECRET_FIELDS}


@router.get("")
async def export_everything(agg: _Agg) -> Response:
    """Items, projects, tags, dependencies and links as one JSON download (read scope)."""
    require_scope("read")
    items = await agg.cache.find_item_rows(
        include_archived=True, include_snoozed=True, limit=NO_LIMIT
    )
    _, edges = await agg.cache.load_relationship_rows()
    payload = {
        "exported_at": datetime.now(UTC).isoformat(),
        "items": [_clean(r) for r in items],
        "projects": [_clean(p) for p in await agg.cache.list_project_rows()],
        "tags": [_clean(t) for t in await agg.cache.list_tag_rows()],
        "dependencies": [list(edge) for edge in edges],
        "pinned": await agg.cache.list_pinned_ids(),
        "priorities": await agg.cache.get_priorities(),
    }
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return Response(
        body=json.dumps(payload, default=str, indent=2).encode(),
        content_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="notesmcp-export-{stamp}.json"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


__all__ = ["router"]
