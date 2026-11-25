"""Make a task repeat (HTTP-only; the next copy is made when the task is completed)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import recurrence as service
from notesmcp.web.deps import get_aggregator, needs_scope

router = APIRouter(prefix="/recurrence", tags=["recurrence"])
items_router = APIRouter(prefix="/items", tags=["recurrence"])
routers = (router, items_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def list_recurrences(agg: _Agg) -> dict[str, dict[str, dict[str, str]]]:
    """Repeat rule and label per repeating task id."""
    return {"recurrences": await service.all_recurrences(agg)}


@items_router.post("/{item_id}/repeat", dependencies=[needs_scope("write")])
async def set_repeat(
    agg: _Agg, item_id: str, rule: Annotated[str, Body(embed=True)]
) -> dict[str, Any]:
    """Repeat a local task: daily, weekly, monthly, yearly, every weekday, every 2 weeks.

    Completing it creates the next copy. 'none' stops repeating.
    """
    return await service.set_recurrence(agg, item_id, rule)


__all__ = ["router"]
