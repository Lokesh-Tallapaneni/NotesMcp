"""A record-type edit pages its records by (created_at, id) within the type from an index, never
by sorting every record of the type (CodeRabbit on #241: the type index put ``archived`` between
the type and the order, so the keyset read sorted)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import ON_POSTGRES, make_cache

pytestmark = pytest.mark.skipif(ON_POSTGRES, reason="reads SQLite's query plan")


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "keyset.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_the_keyset_page_of_a_type_needs_no_sort(cache: UnifiedCache) -> None:
    async with cache._db.query(
        "EXPLAIN QUERY PLAN SELECT * FROM records WHERE type_id = ? "
        "AND (created_at, id) > (?, ?) ORDER BY created_at, id LIMIT ?",
        ("t", "2026-01-01", "a", 100),
    ) as cur:
        steps = [str(row[-1]) async for row in cur]
    plan = " | ".join(steps)
    assert "TEMP B-TREE" not in plan, plan
