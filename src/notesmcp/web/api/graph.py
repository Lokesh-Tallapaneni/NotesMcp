"""Graph read model for the Tree and Map pages."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import graph as graph_service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/graph", tags=["graph"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def api_graph_view(agg: _Agg) -> dict[str, Any]:
    """Items, parents and dependency edges for the Tree and Map pages."""
    return await graph_service.graph_view(agg)


__all__ = ["router"]
