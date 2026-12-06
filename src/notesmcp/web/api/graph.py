"""Graph read model for the Tree and Map pages."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import graph as graph_service
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import (
    GraphViewResponse,
    MapClustersResponse,
    MapViewResponse,
    TreeLevelResponse,
)

router = APIRouter(prefix="/graph", tags=["graph"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def api_graph_view(
    agg: _Agg,
    limit: int = graph_service.GRAPH_PAGE_MAX,
    cursor: str | None = None,
) -> GraphViewResponse:
    """Items, parents and dependency edges, a page at a time (``limit`` + ``cursor``)."""
    return GraphViewResponse(**await graph_service.graph_view(agg, limit=limit, cursor=cursor))


map_router = APIRouter(prefix="/map", tags=["graph"])


@map_router.get("")
async def api_map_view(agg: _Agg, project_id: str | None = None) -> MapViewResponse:
    """The Map: items with dependencies, compact; ``project_id`` narrows it (``none``: loose)."""
    return MapViewResponse(**await graph_service.map_view(agg, project_id=project_id))


@map_router.get("/clusters")
async def api_map_clusters(agg: _Agg) -> MapClustersResponse:
    """One entry per project instead of nodes, for a graph too large to draw."""
    return MapClustersResponse(**await graph_service.map_clusters(agg))


tree_router = APIRouter(prefix="/tree", tags=["graph"])


@tree_router.get("")
async def api_tree_level(
    agg: _Agg,
    parent_id: str | None = None,
    loose: bool = False,
    attention: bool = False,
    limit: int = graph_service.TREE_PAGE,
    cursor: str | None = None,
) -> TreeLevelResponse:
    """One level of the parent/child tree (top level or one item's children), a page at a time."""
    level = await graph_service.tree_level(
        agg, parent_id=parent_id, loose=loose, attention=attention, limit=limit, cursor=cursor
    )
    return TreeLevelResponse(**level)


routers = (router,)
ui_routers = (tree_router, map_router)

__all__ = ["map_router", "router", "routers", "tree_router", "ui_routers"]
