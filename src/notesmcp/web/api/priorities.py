"""Set an item's priority (HTTP-only; local to this server whatever the item's source)."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.cache._priorities import PRIORITY_LEVELS
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.security.scope import require_scope
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/priorities", tags=["priorities"])
items_router = APIRouter(prefix="/items", tags=["priorities"])
routers = (router, items_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]
CLEAR = "none"


@router.get("")
async def list_priorities(agg: _Agg) -> dict[str, dict[str, str]]:
    """Priority per item id (items without one are absent)."""
    return {"priorities": await agg.cache.get_priorities()}


@items_router.post("/{item_id}/priority")
async def set_priority(
    agg: _Agg, item_id: str, level: Annotated[str, Body(embed=True)]
) -> dict[str, str | None]:
    """Set the priority to urgent, high, medium or low; ``none`` clears it."""
    require_scope("write")
    if level != CLEAR and level not in PRIORITY_LEVELS:
        allowed = ", ".join((*PRIORITY_LEVELS, CLEAR))
        raise ValidationError(field="level", reason=f"must be one of {allowed}")
    if await agg.cache.get_item_row(item_id) is None:
        raise NotFoundError(f"item not found: {item_id}")
    await agg.cache.set_priority(item_id, None if level == CLEAR else level)
    return {"priority": None if level == CLEAR else level}


__all__ = ["router"]
