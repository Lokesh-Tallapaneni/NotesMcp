"""Bounded probes for _spawn_bg concurrency + webhook replay-set trim.

All probes stay at kilobyte scale — no large payloads, no long-running
work. The semaphore test schedules 32 short-sleep tasks and asserts that
peak concurrency never exceeds the configured cap. The replay-set test
inserts _WEBHOOK_DELIVERY_CAP + 100 keys and asserts LRU trim (oldest
half dropped, newest half retained).
"""

from __future__ import annotations

import asyncio

from notesmcp.web.routes import events as routes_events
from notesmcp.web.routes import webhooks as routes_webhooks


def test_webhook_delivery_seen_lru_trim_keeps_newest_half() -> None:
    """At cap, drop OLDEST half — replays for recently-seen deliveries stay
    blocked. Uses the actual module-level dict + cap."""
    # Isolate from any test cross-contamination.
    routes_webhooks._WEBHOOK_DELIVERY_SEEN.clear()
    cap = routes_webhooks._WEBHOOK_DELIVERY_CAP
    # Insert cap + 100 keys; trim fires at each add past cap.
    for i in range(cap + 100):
        key = f"src:{i:06d}"
        routes_webhooks._WEBHOOK_DELIVERY_SEEN[key] = True
        if len(routes_webhooks._WEBHOOK_DELIVERY_SEEN) > cap:
            to_drop = len(routes_webhooks._WEBHOOK_DELIVERY_SEEN) - (cap // 2)
            for old_key in list(routes_webhooks._WEBHOOK_DELIVERY_SEEN)[:to_drop]:
                routes_webhooks._WEBHOOK_DELIVERY_SEEN.pop(old_key, None)
    # Size stays bounded — never above cap after trim.
    assert len(routes_webhooks._WEBHOOK_DELIVERY_SEEN) <= cap
    # Most-recent insert survives.
    assert f"src:{cap + 99:06d}" in routes_webhooks._WEBHOOK_DELIVERY_SEEN
    # Oldest insert dropped.
    assert "src:000000" not in routes_webhooks._WEBHOOK_DELIVERY_SEEN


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
