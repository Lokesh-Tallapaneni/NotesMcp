"""Cost of ``UnifiedCache.transaction()`` against a plain BEGIN/COMMIT on one connection.

Both sides run the same single-row upsert 300 times on a migrated temporary cache.

Usage::

    uv run python scripts/bench_transaction.py
"""

from __future__ import annotations

import asyncio
import tempfile
import time
from pathlib import Path

from notesmcp.cache.unified import UnifiedCache

ROUNDS = 300
WARMUP = 30


async def _bench(path: Path) -> tuple[float, float]:
    cache = UnifiedCache(path=str(path))
    await cache.open()
    await cache.migrate()
    try:
        conn = cache._require_conn()

        async def plain_round(item_id: str) -> None:
            await conn.execute("BEGIN IMMEDIATE")
            await cache.upsert_item(id=item_id, source="local", external_id=None, title="x")
            await conn.execute("COMMIT")

        async def managed_round(item_id: str) -> None:
            async with cache.transaction():
                await cache.upsert_item(id=item_id, source="local", external_id=None, title="x")

        for n in range(WARMUP):
            await plain_round(f"warm-plain-{n}")
            await managed_round(f"warm-tx-{n}")

        # Interleaved so both sides see the same table size and disk state.
        plain = managed = 0.0
        for n in range(ROUNDS):
            start = time.perf_counter()
            await plain_round(f"plain-{n}")
            plain += time.perf_counter() - start
            start = time.perf_counter()
            await managed_round(f"tx-{n}")
            managed += time.perf_counter() - start
    finally:
        await cache.close()
    return plain / ROUNDS, managed / ROUNDS


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        plain, managed = asyncio.run(_bench(Path(tmp) / "bench.db"))
    print(f"plain BEGIN/COMMIT on one connection: {plain * 1000:.2f} ms per transaction")
    print(f"UnifiedCache.transaction():           {managed * 1000:.2f} ms per transaction")
    print(f"ratio: {managed / plain:.2f}x")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
