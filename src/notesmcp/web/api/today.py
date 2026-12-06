"""Today read model for the Today page."""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.services import today as today_service
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import CloseTheDayResponse, TodayViewResponse

router = APIRouter(prefix="/today", tags=["today"])


@router.get("/view")
async def api_today_view(agg: Agg) -> TodayViewResponse:
    """Everything the Today page renders."""
    return TodayViewResponse.model_validate(await today_service.today_view(agg))


@router.get("/close")
async def api_close_the_day(agg: Agg) -> CloseTheDayResponse:
    """The end-of-day summary: done today, still open from today, and set for tomorrow."""
    return CloseTheDayResponse.model_validate(await today_service.close_the_day(agg))


routers = ()
ui_routers = (router,)

__all__ = ["router", "routers", "ui_routers"]
