"""Two writes to one item that overlap each log only their own change (AGG-013)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator import AggregatorService
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_a_write_waiting_for_the_lock_does_not_log_the_one_ahead_of_it(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await agg.add_item(title="Plan trip", body="old notes", is_task=True)
    inside, release = asyncio.Event(), asyncio.Event()
    real_write = agg._writes._write_local_row

    async def held_write(row: dict[str, Any]) -> Any:
        if row.get("body") == "new notes" and not release.is_set():
            inside.set()
            await release.wait()
        return await real_write(row)

    monkeypatch.setattr(agg._writes, "_write_local_row", held_write)
    body = asyncio.create_task(agg.update_item(item.id, body="new notes"))
    await asyncio.wait_for(inside.wait(), 5)
    title = asyncio.create_task(agg.update_item(item.id, title="Plan the trip"))
    for _ in range(10):
        await asyncio.sleep(0)
    release.set()
    await asyncio.wait_for(asyncio.gather(body, title), 5)

    oldest_first = [
        json.loads(str(c["diff"]))
        for c in reversed(await agg.cache.list_changes(item_id=str(item.id)))
        if c["op"] == "update_item"
    ]
    assert [set(diff) for diff in oldest_first] == [{"body"}, {"title"}]
