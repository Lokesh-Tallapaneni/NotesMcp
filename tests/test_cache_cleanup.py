"""A cache a test leaves open is closed after it, so no aiosqlite thread outlives the run."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.conftest import closing_leftover_caches

TESTS = Path(__file__).resolve().parent


async def _opened(path: str) -> UnifiedCache:
    cache = UnifiedCache(path=path)
    await cache.open()
    return cache


@pytest.mark.parametrize("in_memory", [True, False])
def test_a_cache_left_open_is_closed_with_both_connections(tmp_path: Path, in_memory: bool) -> None:
    path = ":memory:" if in_memory else str(tmp_path / "u.db")
    with pytest.MonkeyPatch.context() as mp, closing_leftover_caches(mp):
        cache = asyncio.run(_opened(path))
        threads = [c._thread for c in (cache._conn, cache._writer) if c is not None]
        assert all(t.is_alive() for t in threads)
    assert cache._conn is None and cache._writer is None
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()


def test_a_cache_the_test_closed_is_left_alone(tmp_path: Path) -> None:
    with pytest.MonkeyPatch.context() as mp, closing_leftover_caches(mp):
        cache = asyncio.run(_opened(str(tmp_path / "u.db")))
        asyncio.run(cache.close())
    assert cache._conn is None


def test_no_fixture_returns_an_aggregator_it_never_closes() -> None:
    leaks = [
        str(path.relative_to(TESTS))
        for path in sorted(TESTS.rglob("*.py"))
        if re.search(r"return await _build_aggregator\(", path.read_text(encoding="utf-8"))
    ]
    assert leaks == []
