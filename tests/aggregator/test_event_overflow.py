"""A slow live-event subscriber is told to refetch; the subscriber cap is an overload."""

from __future__ import annotations

import pytest

from notesmcp.aggregator import events
from notesmcp.aggregator.events import SHUTDOWN_EVENT, SSE_QUEUE_MAXSIZE, EventBus
from notesmcp.core.errors import TooManySubscribersError


async def test_a_full_queue_becomes_one_resync_counting_every_missed_change() -> None:
    bus = EventBus()
    async with bus.subscribe() as queue:
        for n in range(SSE_QUEUE_MAXSIZE + 5):
            bus.publish_nowait({"type": "item_changed", "item_id": f"i{n}"})
        held = [queue.get_nowait() for _ in range(queue.qsize())]
    resyncs = [e for e in held if e.get("op") == "resync"]
    assert len(resyncs) == 1
    after = held[held.index(resyncs[0]) + 1 :]
    assert resyncs[0]["count"] + len(after) == SSE_QUEUE_MAXSIZE + 5


async def test_an_overflow_keeps_the_shutdown_signal() -> None:
    bus = EventBus()
    async with bus.subscribe() as queue:
        for n in range(SSE_QUEUE_MAXSIZE - 1):
            bus.publish_nowait({"type": "item_changed", "item_id": f"i{n}"})
        bus.close()
        bus.publish_nowait({"type": "item_changed", "item_id": "late"})
        held = [queue.get_nowait() for _ in range(queue.qsize())]
    assert {"type": SHUTDOWN_EVENT} in held


async def test_the_subscriber_cap_is_an_overload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(events, "MAX_SSE_SUBSCRIBERS", 1)
    bus = EventBus()
    async with bus.subscribe():
        with pytest.raises(TooManySubscribersError) as refused:
            async with bus.subscribe():
                pass
    assert refused.value.status == 503 and refused.value.details() == {"max": 1}
