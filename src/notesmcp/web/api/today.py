"""Today read model for the Today page."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.web import task_views
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/today", tags=["today"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/view")
async def api_today_view(agg: _Agg) -> dict[str, Any]:
    """Everything the Today page renders."""
    return await task_views.today_view(agg)


__all__ = ["router"]
