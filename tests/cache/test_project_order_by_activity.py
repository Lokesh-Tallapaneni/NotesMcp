"""Projects ordered by their latest item change: read through an index, fenced in SQL."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.fence import Fence
from tests.databases import SQLITE_QUERY_PLAN, make_cache

_T0 = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.fixture
async def cache(tmp_path: Path) -> Any:
    c = make_cache(str(tmp_path / "notes.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _project(cache: UnifiedCache, pid: str, *, days: int) -> None:
    at = _T0 + timedelta(days=days)
    await cache.upsert_project(
        id=pid, source="local", external_id=None, name=pid, created_at=at, updated_at=at
    )


async def _item(cache: UnifiedCache, iid: str, pid: str, *, days: int) -> None:
    at = _T0 + timedelta(days=days)
    await cache.upsert_item(
        id=iid, source="local", external_id=None, title=iid, project_id=pid,
        created_at=at, updated_at=at,
    )  # fmt: skip


async def test_the_project_whose_items_changed_last_comes_first(cache: UnifiedCache) -> None:
    await _project(cache, "quiet", days=9)  # no items: its own change counts
    await _project(cache, "busy", days=0)
    await _project(cache, "old", days=0)
    await _item(cache, "01ITEM00000000000000000001", "busy", days=12)
    await _item(cache, "01ITEM00000000000000000002", "old", days=3)
    assert await cache.list_project_ids_by_activity() == ["busy", "quiet", "old"]
    fenced = cache.get_fenced_copy(
        Fence(roots=(("old", "read"),), read=frozenset({"old"}), write=frozenset())
    )
    assert await fenced.list_project_ids_by_activity() == ["old"]


@SQLITE_QUERY_PLAN
async def test_the_order_never_scans_every_item(cache: UnifiedCache) -> None:
    sent: list[tuple[str, Any]] = []
    real_query = cache._db.query

    def recording(sql: str, params: Any = ()) -> Any:
        sent.append((sql, params))
        return real_query(sql, params)

    cache._db.query = recording  # type: ignore[method-assign]
    await cache.list_project_ids_by_activity()
    cache._db.query = real_query  # type: ignore[method-assign]
    [(sql, params)] = sent
    async with cache._require_conn().execute(f"EXPLAIN QUERY PLAN {sql}", params) as cur:
        plan = [str(row["detail"]) async for row in cur]
    assert not any(step.startswith("SCAN i") for step in plan), plan
    assert not any("GROUP BY" in step for step in plan), plan
