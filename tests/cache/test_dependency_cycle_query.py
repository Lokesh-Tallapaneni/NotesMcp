"""The dependency cycle check is one recursive query, not one query per task it walks (S5-04)."""

from __future__ import annotations

import itertools
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "deps.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_a_long_chain_is_checked_in_one_query(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = [f"t{n:02d}" for n in range(20)]
    for item_id in ids:
        await cache.upsert_item(id=item_id, source="local", external_id=None, title=item_id)
    for blocker, blocked in itertools.pairwise(ids):
        await cache.add_dependency(blocker_id=blocker, blocked_id=blocked)
    queries: list[str] = []
    real = cache._db.query

    def counting(sql: str, *args: Any, **kwargs: Any) -> Any:
        queries.append(sql)
        return real(sql, *args, **kwargs)

    monkeypatch.setattr(cache._db, "query", counting)
    # t19 blocking t00 would close the chain into a loop; t00 blocking t19 would not.
    assert await cache.has_dep_cycle(blocker_id="t19", blocked_id="t00") is True
    assert len(queries) == 1
    assert await cache.has_dep_cycle(blocker_id="t00", blocked_id="t19") is False
