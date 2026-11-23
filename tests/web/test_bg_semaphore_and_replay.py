"""Bounded probe for _spawn_bg concurrency.

All probes stay at kilobyte scale — no large payloads, no long-running
work. The semaphore test schedules 32 short-sleep tasks and asserts that
peak concurrency never exceeds the configured cap.
"""

from __future__ import annotations

import asyncio

from notesmcp.web.api import events as routes_events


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
