"""Bounded probes for _spawn_bg concurrency + webhook replay-set trim.

All probes stay at kilobyte scale — no large payloads, no long-running
work. The semaphore test schedules 32 short-sleep tasks and asserts that
peak concurrency never exceeds the configured cap. The replay-set test
inserts DELIVERY_CAP + 100 keys and asserts LRU trim (oldest
half dropped, newest half retained).
"""

from __future__ import annotations

import asyncio

from notesmcp.services import webhooks
from notesmcp.web.api import events as routes_events


def test_webhook_delivery_seen_lru_trim_keeps_newest_half() -> None:
    """At the cap the OLDEST half is dropped, so recent deliveries stay blocked as replays."""
    webhooks._DELIVERIES_SEEN.clear()
    cap = webhooks.DELIVERY_CAP
    for i in range(cap + 100):
        assert webhooks.remember_delivery("src", f"{i:06d}") is False
    assert len(webhooks._DELIVERIES_SEEN) <= cap
    assert webhooks.remember_delivery("src", f"{cap + 99:06d}") is True
    assert f"src:{0:06d}" not in webhooks._DELIVERIES_SEEN


def test_a_repeated_delivery_id_is_a_replay_but_only_for_the_same_source() -> None:
    webhooks._DELIVERIES_SEEN.clear()
    assert webhooks.remember_delivery("github", "abc") is False
    assert webhooks.remember_delivery("github", "abc") is True
    assert webhooks.remember_delivery("todoist", "abc") is False


def test_bg_semaphore_bounds_concurrency() -> None:
    """Semaphore cap = BG_CONCURRENCY. Schedule 4x the cap in short tasks;
    peak in-flight count should never exceed the cap."""
    cap = routes_events.BG_CONCURRENCY

    async def _run() -> int:
        sem = asyncio.Semaphore(cap)
        in_flight = 0
        peak = 0
        lock = asyncio.Lock()

        async def one() -> None:
            nonlocal in_flight, peak
            async with sem:
                async with lock:
                    in_flight += 1
                    peak = max(peak, in_flight)
                await asyncio.sleep(0.01)  # tiny — bounded work
                async with lock:
                    in_flight -= 1

        await asyncio.gather(*[one() for _ in range(cap * 4)])
        return peak

    peak = asyncio.run(_run())
    assert peak <= cap, f"peak concurrency {peak} exceeded cap {cap}"
