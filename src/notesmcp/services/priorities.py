"""Item priorities (local to this server, whatever the item's source)."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import PRIORITY_LEVELS


def check_priority(level: str | None) -> None:
    """Refuse a level that is not one of the levels (``None`` clears the priority)."""
    if level is not None and level not in PRIORITY_LEVELS:
        allowed = ", ".join(PRIORITY_LEVELS)
        raise ValidationError(field="priority", reason=f"must be one of {allowed}, or null")


async def set_priority(agg: AggregatorService, item_id: str, level: str | None) -> str | None:
    """Set the level (``None`` clears it) and return what is now stored."""
    check_priority(level)
    await agg.set_priority(item_id, level)
    return level
