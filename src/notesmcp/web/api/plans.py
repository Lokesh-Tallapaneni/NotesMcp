"""Plan a task for a day, apart from its deadline (HTTP-only; local to this server)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import plans as service
from notesmcp.web.deps import get_aggregator, needs_scope

router = APIRouter(prefix="/plans", tags=["plans"])
items_router = APIRouter(prefix="/items", tags=["plans"])
routers = (router, items_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def list_plans(agg: _Agg) -> dict[str, dict[str, dict[str, object]]]:
    """Plan per planned task id."""
    return {"plans": await service.all_plans(agg)}


@items_router.post("/{item_id}/plan", dependencies=[needs_scope("write")])
async def set_plan(
    agg: _Agg,
    item_id: str,
    day: Annotated[str, Body(embed=True)],
    evening: Annotated[bool, Body(False, embed=True)] = False,
) -> dict[str, Any]:
    """Plan a task for today, tomorrow or a date (not a deadline); 'none' clears the plan."""
    return await service.set_plan(agg, item_id, day, evening=evening)


__all__ = ["router"]
