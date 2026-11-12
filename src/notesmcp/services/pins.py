"""Pinned notes."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotFoundError


async def pinned_ids(agg: AggregatorService) -> list[str]:
    """Ids of pinned items, most recently pinned first."""
    return await agg.cache.list_pinned_ids()


async def pin(agg: AggregatorService, item_id: str) -> None:
    """Pin an item (a no-op when already pinned)."""
    if await agg.cache.get_item_row(item_id) is None:
        raise NotFoundError(f"item not found: {item_id}")
    await agg.cache.pin_item(item_id)


async def unpin(agg: AggregatorService, item_id: str) -> None:
    """Unpin an item (a no-op when not pinned)."""
    await agg.cache.unpin_item(item_id)
