"""Tree (/tree) and Map (/map) pages over the item hierarchy and dependency graph."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from veloce import APIRouter, Depends, Request, Response

from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.guards import require_aggregator
from notesmcp.web.relationship_views import build_map_data, build_tree_view

router = APIRouter(tags=["relationships"])


@router.get("/tree")
async def tree_page(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
    filter: str = "all",
) -> Response:
    """Collapsible outline with roll-up progress; ``filter=attention`` shows overdue/blocked."""
    agg = require_aggregator(svc, what="tree_page")
    attention = filter == "attention"
    view = build_tree_view(
        await agg.relationship_graph(), now=datetime.now(UTC), attention_only=attention
    )
    resp: Response = request.app.state.templates.TemplateResponse(
        "tree.html",
        {"view": view, "attention": attention, "view_title": "Tree"},
    )
    return resp


@router.get("/map")
async def map_page(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
) -> Response:
    """Nested boxes for hierarchy with arrows for blocks; the data is drawn client-side."""
    agg = require_aggregator(svc, what="map_page")
    graph = await agg.relationship_graph()
    data = build_map_data(graph, now=datetime.now(UTC), related=await agg.link_pairs())
    resp: Response = request.app.state.templates.TemplateResponse(
        "map.html",
        {
            "map_json": json.dumps(asdict(data)).replace("<", "\\u003c"),
            "item_count": len(data.nodes),
            "longest_chain": data.longest_chain,
            "view_title": "Map",
        },
    )
    return resp


__all__ = ["router"]
