"""Removing an item for good is all or nothing across its dependent rows."""

from __future__ import annotations

import sqlite3

import pytest

from notesmcp.cache.unified import UnifiedCache


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_a_purge_failing_part_way_leaves_the_item_and_its_rows(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="A", source="local", external_id=None, title="a", archived=True)
    await cache.upsert_item(id="B", source="local", external_id=None, title="b", is_task=True)
    tag_id = await cache.upsert_tag(id="T", name="t")
    await cache.add_item_tag(item_id="A", tag_id=tag_id)
    await cache.add_dependency(blocker_id="B", blocked_id="A")
    async with cache.connect() as conn:
        await conn.execute(
            "CREATE TRIGGER fail_delete BEFORE DELETE ON items "
            "BEGIN SELECT RAISE(ABORT, 'disk full'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="disk full"):
        await cache.delete_archived_items(["A"])
    assert await cache.get_item_row("A") is not None
    assert (await cache.get_tag_names_for_items(["A"])).get("A") == ["t"]
    assert await cache.list_blockers(item_id="A") == ["B"]
