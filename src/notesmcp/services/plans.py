"""Plan a task for a day without giving it a deadline (kept on this server)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services._shared import require_item

CLEAR = "none"


def resolve_day(text: str, today: date) -> date:
    """Read ``today``, ``tomorrow`` or an ISO date; a day in the past is refused."""
    word = text.strip().lower()
    if word == "today":
        return today
    if word == "tomorrow":
        return today + timedelta(days=1)
    try:
        day = date.fromisoformat(word)
    except ValueError as e:
        raise ValidationError(
            field="day", reason="use today, tomorrow, none, or a date like 2026-12-01"
        ) from e
    if day < today:
        raise ValidationError(field="day", reason="that day has passed; plan for today or later")
    return day


async def all_plans(agg: AggregatorService) -> dict[str, dict[str, object]]:
    """The plan of every planned task."""
    return await agg.cache.get_plans()


async def set_plan(
    agg: AggregatorService, item_id: str, day: str, *, evening: bool = False
) -> dict[str, Any]:
    """Plan an open task for a day (``none`` clears it) and return what is now stored."""
    row = await require_item(agg, item_id)
    if not bool(row["is_task"]):
        raise ValidationError(field="plan", reason="only tasks can be planned; this is a note")
    if day.strip().lower() == CLEAR:
        await agg.cache.set_plan(item_id, None)
        return {"plan": None}
    if bool(row["done"]):
        raise ValidationError(field="plan", reason="this task is done; reopen it to plan it")
    chosen = resolve_day(day, agg.local_day.today())
    await agg.cache.set_plan(item_id, chosen.isoformat(), evening=evening)
    return {"plan": {"day": chosen.isoformat(), "evening": evening}}
