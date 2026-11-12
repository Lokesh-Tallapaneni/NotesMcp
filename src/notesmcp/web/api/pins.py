"""Pin items to the top of the Notes list."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import require_scope
from notesmcp.services import pins as service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/pins", tags=["pins"])
items_router = APIRouter(prefix="/items", tags=["pins"])
routers = (router, items_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def list_pinned(agg: _Agg) -> dict[str, list[str]]:
    """Ids of pinned items, most recently pinned first."""
    return {"ids": await service.pinned_ids(agg)}


@items_router.post("/{item_id}/pin")
async def pin_item(agg: _Agg, item_id: str) -> dict[str, bool]:
    """Pin an item."""
    require_scope("write")
    await service.pin(agg, item_id)
    return {"pinned": True}


@items_router.post("/{item_id}/unpin")
async def unpin_item(agg: _Agg, item_id: str) -> dict[str, bool]:
    """Unpin an item."""
    require_scope("write")
    await service.unpin(agg, item_id)
    return {"pinned": False}


__all__ = ["router"]
