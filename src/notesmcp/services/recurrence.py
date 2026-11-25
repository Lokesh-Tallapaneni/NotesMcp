"""Repeat rules for local tasks (kept on this server, with the follow-up made on completion)."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.core.recurrence import parse_rule, todoist_phrase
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
    if row["source"] == "todoist":
        return await _set_at_todoist(agg, item_id, text)
    if row["source"] != "local":
        raise ValidationError(
            field="repeat",
            reason=(
                "repeating is available for local and Todoist tasks; "
                f"this one lives in {row['source']}"
            ),
        )
    if text.strip().lower() == CLEAR:
        await agg.cache.set_recurrence(item_id, None)
        return {"repeat": None}
    rule = parse_rule(text)
    await agg.cache.set_recurrence(item_id, rule.key())
    return {"repeat": {"rule": rule.key(), "label": rule.label()}}


async def _set_at_todoist(agg: AggregatorService, item_id: str, text: str) -> dict[str, Any]:
    """Todoist keeps the repeat itself: send it there and report what it will now do."""
    if text.strip().lower() == CLEAR:
        await agg.set_remote_repeat(as_item_id(item_id), None)
        return {"repeat": None}
    rule = parse_rule(text)
    await agg.set_remote_repeat(as_item_id(item_id), todoist_phrase(rule))
    return {"repeat": {"rule": None, "label": todoist_phrase(rule), "managed_by": "todoist"}}
