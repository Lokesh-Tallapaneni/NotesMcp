"""Re-syncing an item that has not changed leaves its row, its search entry and the graph alone."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

WHEN = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _fields(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "I1",
        "source": "github",
        "external_id": "o/r#1",
        "title": "Fix login",
        "body": "steps",
        "is_task": True,
        "created_at": WHEN,
        "updated_at": WHEN,
        "raw_payload": '{"n": 1}',
    }
    return {**base, **over}


async def test_an_identical_upsert_does_not_move_the_graph_version(cache: UnifiedCache) -> None:
    await cache.upsert_item(**_fields())
    before = await cache.get_change_stamp()
    await cache.upsert_item(**_fields())
    assert await cache.get_change_stamp() == before


@pytest.mark.parametrize(
    "change",
    [{"title": "Fix logout"}, {"done": True, "done_at": WHEN}, {"raw_payload": '{"n": 2}'}],
    ids=["title", "done", "payload"],
)
async def test_a_real_change_is_still_written(cache: UnifiedCache, change: dict[str, Any]) -> None:
    await cache.upsert_item(**_fields())
    await cache.upsert_item(**_fields(**change))
    [row] = await cache.get_item_rows_by_ids(["I1"])
    for key, value in change.items():
        expected = value.isoformat() if isinstance(value, datetime) else value
        assert row[key] == (int(expected) if isinstance(expected, bool) else expected)


async def test_a_placeholder_is_filled_by_an_identical_upsert(cache: UnifiedCache) -> None:
    await cache.upsert_item(**_fields())
    await cache._require_conn().execute("UPDATE items SET is_placeholder = 1 WHERE id = 'I1'")
    await cache.upsert_item(**_fields())
    [row] = await cache.get_item_rows_by_ids(["I1"])
    assert row["is_placeholder"] == 0
