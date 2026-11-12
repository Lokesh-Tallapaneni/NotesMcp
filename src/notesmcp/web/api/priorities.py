"""Set an item's priority (HTTP-only; local to this server whatever the item's source)."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import require_scope
from notesmcp.services import priorities as service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/priorities", tags=["priorities"])
items_router = APIRouter(prefix="/items", tags=["priorities"])
routers = (router, items_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def list_priorities(agg: _Agg) -> dict[str, dict[str, str]]:
    """Priority per item id (items without one are absent)."""
    return {"priorities": await service.all_priorities(agg)}


@items_router.post("/{item_id}/priority")
async def set_priority(
    agg: _Agg, item_id: str, level: Annotated[str, Body(embed=True)]
) -> dict[str, str | None]:
    """Set the priority to urgent, high, medium or low; ``none`` clears it."""
    require_scope("write")
    return {"priority": await service.set_priority(agg, item_id, level)}


__all__ = ["router"]
