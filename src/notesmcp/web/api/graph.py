"""Graph read model for the Tree and Map pages."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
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
    view: str | None = None,
    project_id: str | None = None,
    clusters: bool = False,
) -> GraphViewResponse | MapViewResponse | MapClustersResponse:
    """Items, parents and dependency edges for the Tree; map views for the Map.

    ``view=map`` (or a ``project_id``) gives only items with dependencies, compact;
    ``clusters=1`` gives one entry per project instead of nodes, for large graphs.
    """
    if clusters:
        return MapClustersResponse(**await graph_service.map_clusters(agg))
    if view == "map" or project_id is not None:
        return MapViewResponse(**await graph_service.map_view(agg, project_id=project_id))
    if view is not None:
        raise ValidationError(field="view", reason="must be 'map' or left out")
    return GraphViewResponse(**await graph_service.graph_view(agg))


tree_router = APIRouter(prefix="/tree", tags=["graph"])


@tree_router.get("")
async def api_tree_level(
    agg: _Agg,
    parent_id: str | None = None,
    loose: bool = False,
    attention: bool = False,
    offset: int = 0,
    limit: int = graph_service.TREE_PAGE,
) -> TreeLevelResponse:
    """One level of the parent/child tree (top level or one item's children), a page at a time."""
    level = await graph_service.tree_level(
        agg, parent_id=parent_id, loose=loose, attention=attention, offset=offset, limit=limit
    )
    return TreeLevelResponse(**level)


routers = (router, tree_router)

__all__ = ["router", "routers", "tree_router"]
