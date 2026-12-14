"""Readers that take a list of ids work past SQLite's bound-variable limit (32,766)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

MANY = [f"I{n:06d}" for n in range(40_000)]


@pytest.fixture
async def cache(tmp_path) -> AsyncIterator[UnifiedCache]:  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    await c.upsert_item(id="I000001", source="local", external_id=None, title="t", is_task=True)
    yield c
    await c.close()


CALLS: dict[str, Callable[[UnifiedCache], Awaitable[Any]]] = {
    "get_assignees": lambda c: c.get_assignees(MANY),
    "get_priorities": lambda c: c.get_priorities(MANY),
    "get_recurrences": lambda c: c.get_recurrences(MANY),
    "get_plans": lambda c: c.get_plans(MANY),
    "get_plans up_to": lambda c: c.get_plans(MANY, up_to="2026-12-31"),
    "get_item_rows_by_ids": lambda c: c.get_item_rows_by_ids(MANY),
    "dismiss_changes_for_items": lambda c: c.dismiss_changes_for_items(MANY),
}


@pytest.mark.parametrize("name", sorted(CALLS))
async def test_forty_thousand_ids_do_not_exceed_the_variable_limit(
    cache: UnifiedCache, name: str
) -> None:
    await CALLS[name](cache)


async def test_a_chunked_read_still_finds_rows_in_every_chunk(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="I039999", source="local", external_id=None, title="u")
    rows = await cache.get_item_rows_by_ids(MANY)
    assert sorted(str(r["id"]) for r in rows) == ["I000001", "I039999"]
