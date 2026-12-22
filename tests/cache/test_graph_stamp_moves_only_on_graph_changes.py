"""The graph stamp moves when a column the graph reads changes value, not when it is merely set."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = make_cache(str(tmp_path / "g.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _upsert(cache: UnifiedCache, **changes: Any) -> None:
    fields: dict[str, Any] = {
        "id": "01GRAPH0000000000000000001",
        "source": "todoist",
        "external_id": "t1",
        "title": "Pay rent",
        "body": "first",
        "is_task": True,
    }
    await cache.upsert_item(**{**fields, **changes})


async def test_a_body_only_change_or_an_unchanged_resync_keeps_the_stamp(
    cache: UnifiedCache,
) -> None:
    await _upsert(cache)
    stamp = await cache.get_change_stamp()
    await _upsert(cache)  # a sync that finds nothing new
    await _upsert(cache, body="edited")
    assert await cache.get_change_stamp() == stamp


@pytest.mark.parametrize("change", [{"title": "Pay rent today"}, {"done": True}])
async def test_a_change_the_graph_reads_moves_the_stamp(
    cache: UnifiedCache, change: dict[str, Any]
) -> None:
    await _upsert(cache)
    stamp = await cache.get_change_stamp()
    await _upsert(cache, **change)
    assert await cache.get_change_stamp() > stamp
