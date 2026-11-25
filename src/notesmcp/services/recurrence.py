"""Repeat rules for local tasks (kept on this server, with the follow-up made on completion)."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.recurrence import parse_rule
from notesmcp.services._shared import require_item

CLEAR = "none"


async def all_recurrences(agg: AggregatorService) -> dict[str, dict[str, str]]:
    """Rule key and label per repeating item id."""
    return {
        item_id: {"rule": key, "label": parse_rule(key).label()}
        for item_id, key in (await agg.cache.get_recurrences()).items()
    }


async def set_recurrence(agg: AggregatorService, item_id: str, text: str) -> dict[str, Any]:
    """Make a local task repeat (``none`` stops it) and return what is now stored."""
    row = await require_item(agg, item_id)
    if not bool(row["is_task"]):
        raise ValidationError(field="repeat", reason="only tasks can repeat; this item is a note")
    if row["source"] != "local":
        raise ValidationError(
            field="repeat",
            reason=f"repeating is available for local tasks; this one lives in {row['source']}",
        )
    if text.strip().lower() == CLEAR:
        await agg.cache.set_recurrence(item_id, None)
        return {"repeat": None}
    rule = parse_rule(text)
    await agg.cache.set_recurrence(item_id, rule.key())
    return {"repeat": {"rule": rule.key(), "label": rule.label()}}
