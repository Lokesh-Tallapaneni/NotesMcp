"""Activity's Who, action and refused filters narrow the whole change log, not the loaded page."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services.inbox import list_changes
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    built = await _build_aggregator()
    try:
        item = await built.add_item(title="Agent's item")
        # The one agent change and the one refused write are older than a page of people's edits.
        await built.cache.record_item_change(
            item_id=str(item.id),
            op="set_due",
            actor_prefix="k",
            actor_label="agent",
            request_id=None,
            by_agent=True,
            diff={"due_at": [None, "2026-12-30T00:00:00+00:00"]},
        )
        await built.cache.record_item_change(
            item_id=str(item.id),
            op="refused:write",
            actor_prefix="r",
            actor_label="reader",
            request_id=None,
            by_agent=True,
            diff=None,
        )
        for n in range(60):
            await built.update_item(item.id, title=f"Edit {n}")
        yield built
    finally:
        await built.cache.close()


async def _all(agg: AggregatorService, **filters: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cursor = None
    while True:
        page = await list_changes(agg, limit=50, cursor=cursor, days=30, **filters)
        rows += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return rows


async def test_agents_finds_an_agent_change_older_than_the_first_page(
    agg: AggregatorService,
) -> None:
    page = await list_changes(agg, limit=50, days=30, who="agents")
    assert [e["op"] for e in page["items"]] == ["refused:write", "set_due"]
    assert page["next_cursor"] is None


async def test_people_leaves_agents_out(agg: AggregatorService) -> None:
    rows = await _all(agg, who="people")
    assert rows and not any(e["is_agent"] for e in rows)


async def test_one_action_and_refused_writes_are_filtered_on_the_server(
    agg: AggregatorService,
) -> None:
    due = await list_changes(agg, limit=50, days=30, op="set_due")
    assert [e["op"] for e in due["items"]] == ["set_due"]
    refused = await list_changes(agg, limit=50, days=30, op="refused")
    assert [e["refused"] for e in refused["items"]] == [True]


async def test_a_cursor_belongs_to_its_filters(agg: AggregatorService) -> None:
    first = await list_changes(agg, limit=50, days=30)
    assert first["next_cursor"]
    with pytest.raises(ValidationError):
        await list_changes(agg, limit=50, days=30, who="people", cursor=first["next_cursor"])


@pytest.mark.parametrize(("field", "value"), [("who", "robots"), ("op", " ")])
async def test_an_unknown_filter_is_refused(agg: AggregatorService, field: str, value: str) -> None:
    with pytest.raises(ValidationError) as err:
        await list_changes(agg, limit=50, **{field: value})
    assert err.value.field == field
