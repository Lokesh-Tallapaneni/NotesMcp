"""Item priorities (local to this server, whatever the item's source)."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService
from notesmcp.cache._priorities import PRIORITY_LEVELS
from notesmcp.core.errors import ValidationError

CLEAR = "none"


def check_priority(level: str) -> None:
    """Refuse a level that is neither one of the levels nor ``none``."""
    if level != CLEAR and level not in PRIORITY_LEVELS:
        allowed = ", ".join((*PRIORITY_LEVELS, CLEAR))
        raise ValidationError(field="priority", reason=f"must be one of {allowed}")


async def set_priority(agg: AggregatorService, item_id: str, level: str) -> str | None:
    """Set the level (``none`` clears it) and return what is now stored."""
    check_priority(level)
    stored = None if level == CLEAR else level
    await agg.set_priority(item_id, stored)
    return stored
