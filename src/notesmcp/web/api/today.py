"""Today read model for the Today page."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import today as today_service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/today", tags=["today"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/view")
async def api_today_view(agg: _Agg) -> dict[str, Any]:
    """Everything the Today page renders."""
    return await today_service.today_view(agg)


@router.get("/close")
async def api_close_the_day(agg: _Agg) -> dict[str, Any]:
    """The end-of-day summary: done today, still open from today, and set for tomorrow."""
    return await today_service.close_the_day(agg)


__all__ = ["router"]
