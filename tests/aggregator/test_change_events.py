"""B4: every recorded item change is pushed to the event stream (design B04)."""

from __future__ import annotations

import asyncio

from tests.web.conftest import _build_aggregator


async def _drain(queue: asyncio.Queue[dict]) -> list[dict]:  # type: ignore[type-arg]
    out = []
    while not queue.empty():
        out.append(queue.get_nowait())
    return out


async def test_a_new_item_and_an_edit_each_publish_one_item_changed_event() -> None:
    svc = await _build_aggregator()
    async with svc.subscribe_events() as queue:
        item = await svc.add_item(title="live", is_task=True)
        await svc.update_item(item.id, title="live 2")
        events = [e for e in await _drain(queue) if e["type"] == "item_changed"]
    assert [e["op"] for e in events] == ["add_item", "update_item"]
    assert all(e["item_id"] == str(item.id) and "actor" in e and "by_agent" in e for e in events)


async def test_a_refused_write_is_not_a_change() -> None:
    svc = await _build_aggregator()
    async with svc.subscribe_events() as queue:
        await svc.cache.record_item_change(
            item_id="x",
            op="refused:archive_item:block",
            actor_prefix="k",
            actor_label="agent",
            request_id=None,
            by_agent=True,
        )
        assert [e for e in await _drain(queue) if e["type"] == "item_changed"] == []


async def test_no_subscriber_is_not_an_error() -> None:
    svc = await _build_aggregator()
    await svc.add_item(title="nobody listening")
