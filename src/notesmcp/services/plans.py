"""Plan a task for a day without giving it a deadline (kept on this server)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services._shared import require_item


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
            field="day", reason="use today, tomorrow or a date like 2026-12-01 (null clears)"
        ) from e
    if day < today:
        raise ValidationError(field="day", reason="that day has passed; plan for today or later")
    return day


async def check_plan(
    agg: AggregatorService,
    item_id: str,
    day: str | None,
    *,
    is_task: bool | None = None,
    done: bool | None = None,
) -> date | None:
    """The day to plan for (None clears the plan), or the reason this item cannot be planned.

    ``is_task`` and ``done`` are what the item will be once the same edit is applied.
    """
    row = await require_item(agg, item_id)
    if not (bool(row["is_task"]) if is_task is None else is_task):
        raise ValidationError(field="plan", reason="only tasks can be planned; this is a note")
    if day is None:
        return None
    if bool(row["done"]) if done is None else done:
        raise ValidationError(field="plan", reason="this task is done; reopen it to plan it")
    return resolve_day(day, agg.local_day.today())


class PlanSet(TypedDict):
    plan: dict[str, Any] | None


async def set_plan(
    agg: AggregatorService, item_id: str, day: str | None, *, evening: bool = False
) -> PlanSet:
    """Plan an open task for a day (``None`` clears it) and return what is now stored."""
    chosen = await check_plan(agg, item_id, day)
    if chosen is None:
        await agg.set_plan(item_id, None)
        return {"plan": None}
    await agg.set_plan(item_id, chosen.isoformat(), evening=evening)
    return {"plan": {"day": chosen.isoformat(), "evening": evening}}
