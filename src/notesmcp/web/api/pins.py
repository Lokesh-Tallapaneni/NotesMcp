"""Pin items to the top of the Notes list."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotFoundError
from notesmcp.security.scope import require_scope
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/pins", tags=["pins"])
items_router = APIRouter(prefix="/items", tags=["pins"])
routers = (router, items_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def list_pinned(agg: _Agg) -> dict[str, list[str]]:
    """Ids of pinned items, most recently pinned first."""
    return {"ids": await agg.cache.list_pinned_ids()}


@items_router.post("/{item_id}/pin")
async def pin_item(agg: _Agg, item_id: str) -> dict[str, bool]:
    """Pin an item."""
    require_scope("write")
    if await agg.cache.get_item_row(item_id) is None:
        raise NotFoundError(f"item not found: {item_id}")
    await agg.cache.pin_item(item_id)
    return {"pinned": True}


@items_router.post("/{item_id}/unpin")
async def unpin_item(agg: _Agg, item_id: str) -> dict[str, bool]:
    """Unpin an item."""
    require_scope("write")
    await agg.cache.unpin_item(item_id)
    return {"pinned": False}


__all__ = ["router"]
