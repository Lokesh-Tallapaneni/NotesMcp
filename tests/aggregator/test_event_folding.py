"""Only a bulk operation's own item_changed events are folded into its one summary event."""

from __future__ import annotations

import asyncio

from notesmcp.aggregator.events import EventBus


async def test_another_requests_event_is_delivered_while_a_bulk_folds() -> None:
    bus = EventBus()
    in_bulk = asyncio.Event()
    other_done = asyncio.Event()

    async def bulk() -> None:
        with bus.coalesce_item_changes():
            bus.publish_nowait({"type": "item_changed", "item_id": "B1"})
            in_bulk.set()
            await other_done.wait()
            bus.publish_nowait({"type": "item_changed", "item_id": "B2"})

    async def other() -> None:
        await in_bulk.wait()
        bus.publish_nowait({"type": "item_changed", "item_id": "X"})
        other_done.set()

    async with bus.subscribe() as queue:
        await asyncio.gather(bulk(), other())
        received = [queue.get_nowait() for _ in range(queue.qsize())]
    assert received == [
        {"type": "item_changed", "item_id": "X", "seq": 1},
        {"type": "item_changed", "op": "bulk", "count": 2, "seq": 2},
    ]


async def test_nested_folding_publishes_once_from_the_outer_block() -> None:
    bus = EventBus()
    async with bus.subscribe() as queue:
        with bus.coalesce_item_changes():
            bus.publish_nowait({"type": "item_changed", "item_id": "A"})
            with bus.coalesce_item_changes():
                bus.publish_nowait({"type": "item_changed", "item_id": "B"})
        received = [queue.get_nowait() for _ in range(queue.qsize())]
    assert received == [{"type": "item_changed", "op": "bulk", "count": 2, "seq": 1}]
