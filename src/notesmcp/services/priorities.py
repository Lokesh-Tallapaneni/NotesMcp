"""Item priorities (local to this server, whatever the item's source)."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService
from notesmcp.cache._priorities import PRIORITY_LEVELS
from notesmcp.core.errors import NotFoundError, ValidationError

CLEAR = "none"


async def all_priorities(agg: AggregatorService) -> dict[str, str]:
    """Priority per item id; items without one are absent."""
    return await agg.cache.get_priorities()


async def set_priority(agg: AggregatorService, item_id: str, level: str) -> str | None:
    """Set the level (``none`` clears it) and return what is now stored."""
    if level != CLEAR and level not in PRIORITY_LEVELS:
        allowed = ", ".join((*PRIORITY_LEVELS, CLEAR))
        raise ValidationError(field="level", reason=f"must be one of {allowed}")
    if await agg.cache.get_item_row(item_id) is None:
        raise NotFoundError(f"item not found: {item_id}")
    stored = None if level == CLEAR else level
    await agg.cache.set_priority(item_id, stored)
    return stored
