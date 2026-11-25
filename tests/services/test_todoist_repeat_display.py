"""E1 follow-up: a Todoist task's own repeat is shown on its page, read-only."""

from __future__ import annotations

import json

from notesmcp.aggregator import AggregatorService
from notesmcp.services.items import item_view
from tests.web.conftest import _build_aggregator


async def _as_todoist(agg: AggregatorService, item_id: str, due: dict[str, object]) -> None:
    conn = agg.cache._require_conn()
    await conn.execute(
        "UPDATE items SET source = 'todoist', raw_payload = ? WHERE id = ?",
        (json.dumps({"due": due}), item_id),
    )


async def test_s01_a_recurring_todoist_task_shows_its_repeat_text() -> None:
    agg = await _build_aggregator()
    item = await agg.add_item(title="Water plants", is_task=True)
    await _as_todoist(agg, str(item.id), {"is_recurring": True, "string": "every other day"})
    view = await item_view(agg, str(item.id))
    assert view["repeat"] == {"rule": None, "label": "every other day", "managed_by": "todoist"}


async def test_s02_a_one_off_todoist_task_shows_no_repeat() -> None:
    agg = await _build_aggregator()
    item = await agg.add_item(title="Once", is_task=True)
    await _as_todoist(agg, str(item.id), {"is_recurring": False, "string": "tomorrow"})
    assert (await item_view(agg, str(item.id)))["repeat"] is None


async def test_s03_a_local_rule_wins_over_nothing_and_local_tasks_are_untouched() -> None:
    agg = await _build_aggregator()
    item = await agg.add_item(title="Local", is_task=True)
    assert (await item_view(agg, str(item.id)))["repeat"] is None
