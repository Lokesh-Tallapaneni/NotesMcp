"""Graph read model for the Tree and Map pages."""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.services import graph as graph_service
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import (
    GraphViewResponse,
    MapClustersResponse,
    MapViewResponse,
    TreeLevelResponse,
)

router = APIRouter(prefix="/graph", tags=["graph"])


@router.get("")
async def api_graph_view(
    agg: Agg,
    limit: int = graph_service.GRAPH_PAGE_MAX,
    cursor: str | None = None,
) -> GraphViewResponse:
    """Items, parents and dependency edges, a page at a time (``limit`` + ``cursor``)."""
    return GraphViewResponse.model_validate(
        await graph_service.graph_view(agg, limit=limit, cursor=cursor)
    )


map_router = APIRouter(prefix="/map", tags=["graph"])


@map_router.get("")
async def api_map_view(agg: Agg, project_id: str | None = None) -> MapViewResponse:
    """The Map: items with dependencies, compact; ``project_id`` narrows it (``none``: loose)."""
    return MapViewResponse.model_validate(await graph_service.map_view(agg, project_id=project_id))


@map_router.get("/clusters")
async def api_map_clusters(agg: Agg) -> MapClustersResponse:
    """One entry per project instead of nodes, for a graph too large to draw."""
    return MapClustersResponse.model_validate(await graph_service.map_clusters(agg))


tree_router = APIRouter(prefix="/tree", tags=["graph"])


@tree_router.get("")
async def api_tree_level(
    agg: Agg,
    parent_id: str | None = None,
    loose: bool = False,
    attention: bool = False,
    limit: int = graph_service.TREE_PAGE,
    cursor: str | None = None,
    project_id: str | None = None,
    q: str | None = None,
) -> TreeLevelResponse:
    """One level of the parent/child tree (top level or one item's children), a page at a time.

    ``project_id`` keeps one project's tree; ``q`` keeps the matches with their parents and
    children.
    """
    level = await graph_service.tree_level(
        agg,
        parent_id=parent_id,
        loose=loose,
        attention=attention,
        limit=limit,
        cursor=cursor,
        project_id=project_id,
        q=q,
    )
    return TreeLevelResponse.model_validate(level)


routers = ()
ui_routers = (router, tree_router, map_router)

__all__ = ["map_router", "router", "routers", "tree_router", "ui_routers"]
