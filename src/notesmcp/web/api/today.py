"""Today read model for the Today page."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import today as today_service
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import CloseTheDayResponse, TodayViewResponse

router = APIRouter(prefix="/today", tags=["today"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/view")
async def api_today_view(agg: _Agg) -> TodayViewResponse:
    """Everything the Today page renders."""
    return TodayViewResponse(**await today_service.today_view(agg))


@router.get("/close")
async def api_close_the_day(agg: _Agg) -> CloseTheDayResponse:
    """The end-of-day summary: done today, still open from today, and set for tomorrow."""
    return CloseTheDayResponse(**await today_service.close_the_day(agg))


routers = ()
ui_routers = (router,)

__all__ = ["router", "routers", "ui_routers"]
