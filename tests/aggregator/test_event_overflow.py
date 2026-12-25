"""A slow live-event subscriber is told to refetch; the subscriber cap is an overload."""

from __future__ import annotations

import pytest

from notesmcp.aggregator import events
from notesmcp.aggregator.events import (
    SHUTDOWN_EVENT,
    SSE_QUEUE_MAXSIZE,
    SUBSCRIBER_RETRY_AFTER_SECS,
    EventBus,
)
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
    assert refused.value.status == 503
    assert refused.value.details() == {"max": 1, "retry_after": SUBSCRIBER_RETRY_AFTER_SECS}


async def test_a_reconnect_gets_the_events_it_missed() -> None:
    bus = EventBus()
    for n in range(3):
        bus.publish_nowait({"type": "item_changed", "item_id": f"i{n}"})
    async with bus.subscribe(last_event_id=bus.event_id(1)) as queue:
        replayed = [queue.get_nowait() for _ in range(queue.qsize())]
    assert [(e["item_id"], e["seq"]) for e in replayed] == [("i1", 2), ("i2", 3)]


async def test_a_reconnect_past_the_kept_events_is_told_to_refetch() -> None:
    from notesmcp.aggregator.events import REPLAY_BUFFER_SIZE

    bus = EventBus()
    for n in range(REPLAY_BUFFER_SIZE + 10):
        bus.publish_nowait({"type": "item_changed", "item_id": f"i{n}"})
    async with bus.subscribe(last_event_id=bus.event_id(2)) as queue:
        (only,) = [queue.get_nowait() for _ in range(queue.qsize())]
    assert only["op"] == "resync" and only["count"] == REPLAY_BUFFER_SIZE + 8


async def test_a_reconnect_with_nothing_missed_gets_nothing() -> None:
    bus = EventBus()
    async with bus.subscribe(last_event_id=bus.event_id(0)) as queue:
        assert queue.qsize() == 0


@pytest.mark.parametrize("last_event_id", ["0badb00t-20", "20", "garbage", "{boot}-999"])
async def test_an_id_from_before_a_restart_is_told_to_refetch(last_event_id: str) -> None:
    # The client saw 20 events of the last process; this one has already sent 30 of its own, so
    # a bare count would replay 21-30 as if nothing else had been missed.
    bus = EventBus()
    for n in range(30):
        bus.publish_nowait({"type": "item_changed", "item_id": f"i{n}"})
    async with bus.subscribe(last_event_id=last_event_id.format(boot=bus.boot)) as queue:
        held = [queue.get_nowait() for _ in range(queue.qsize())]
    assert [e["op"] for e in held] == ["resync"]


def test_two_processes_number_their_events_apart() -> None:
    assert EventBus().event_id(7) != EventBus().event_id(7)
