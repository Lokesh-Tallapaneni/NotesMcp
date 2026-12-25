"""Lookups over many inputs read one query per chunk, not one per input (S5-05)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "lookups.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _count(cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch, table: str) -> list[str]:
    seen: list[str] = []
    real = cache._db.query

    def counting(sql: str, *args: Any, **kwargs: Any) -> Any:
        if table in sql:
            seen.append(sql)
        return real(sql, *args, **kwargs)

    monkeypatch.setattr(cache._db, "query", counting)
    return seen


async def test_the_descendants_of_many_roots_are_read_at_once(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    for pid, parent in (("a", None), ("a1", "a"), ("a11", "a1"), ("b", None), ("c", None)):
        await cache.upsert_project(
            id=pid, source="local", external_id=None, name=pid.upper(), parent_id=parent
        )
    reads = _count(cache, monkeypatch, "projects")
    tree = await cache.list_project_descendants(["a", "b", "nope"])
    assert tree == {
        "a": frozenset({"a", "a1", "a11"}),
        "b": frozenset({"b"}),
        "nope": frozenset(),
    }
    assert len(reads) == 1


async def test_items_a_source_deleted_are_found_at_once(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    for n in range(5):
        await cache.upsert_item(id=f"i{n}", source="github", external_id=f"o/r#{n}", title="t")
    reads = _count(cache, monkeypatch, "external_id IN")
    gone, _ = await cache.remove_items_by_external_id(
        source="github", external_ids={f"o/r#{n}" for n in range(4)} | {"o/r#99"}
    )
    assert sorted(gone) == ["i0", "i1", "i2", "i3"]
    assert len(reads) == 1
