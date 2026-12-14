"""P22 measurement, kept as a regression guard.

Reads and writes share one aiosqlite connection. Measured on the development machine, a
3,000-row sync burst moved read p95 from about 28 ms to about 43 ms and left the median alone, so
no second connection was added (a transaction on a shared connection would also sweep in unrelated
writes). This test fails if that stops being true.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

BASELINE_ROWS = 1500
BURST_ROWS = 1500


async def _read_round(cache: UnifiedCache, rounds: int) -> list[float]:
    latencies = []
    for _ in range(rounds):
        started = time.perf_counter()
        await cache.count_items()
        await cache.search_item_rows("item", limit=20)
        await cache.find_item_rows(limit=50)
        latencies.append((time.perf_counter() - started) * 1000)
        await asyncio.sleep(0.005)
    return latencies


async def _write_burst(cache: UnifiedCache, rows: int, prefix: str) -> None:
    for i in range(rows):
        await cache.upsert_item(
            id=f"{prefix}{i:06d}",
            source="github",
            external_id=f"o/r#{prefix}{i}",
            title=f"item {i}",
            body="x" * 200,
        )


def _p95(values: list[float]) -> float:
    return sorted(values)[max(0, int(len(values) * 0.95) - 1)]


async def test_reads_stay_responsive_during_a_large_write_burst(tmp_path: Path) -> None:
    cache = make_cache(str(tmp_path / "contention.db"))
    await cache.open()
    await cache.migrate()
    try:
        await _write_burst(cache, BASELINE_ROWS, "base")
        baseline = await _read_round(cache, 40)

        writer = asyncio.create_task(_write_burst(cache, BURST_ROWS, "burst"))
        during: list[float] = []
        while not writer.done():
            during += await _read_round(cache, 5)
        await writer

        assert during, "the burst finished before any read ran"
        # Generous: a return to "every read waits behind the whole sync" would be seconds.
        assert _p95(during) < max(_p95(baseline) * 5, 300), (_p95(baseline), _p95(during))
    finally:
        await cache.close()
