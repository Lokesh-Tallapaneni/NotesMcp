"""Every item gets a short number (#123) from a counter, so a number is never given twice."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache._item_numbers import item_id_by_number
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _number(cache: UnifiedCache, item_id: str) -> int | None:
    row = await cache.get_item_row(item_id)
    assert row is not None
    return row["number"]


async def test_items_are_numbered_in_the_order_they_are_stored(cache: UnifiedCache) -> None:
    for item_id in ("A", "B", "C"):
        await cache.upsert_item(id=item_id, source="local", external_id=None, title=item_id)
    assert [await _number(cache, i) for i in ("A", "B", "C")] == [1, 2, 3]


async def test_an_update_keeps_the_number(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="A", source="local", external_id=None, title="a")
    await cache.upsert_item(id="A", source="local", external_id=None, title="renamed")
    await cache.upsert_item(id="G", source="github", external_id="o/r#4", title="g")
    await cache.upsert_item(id="G2", source="github", external_id="o/r#4", title="g again")
    assert (await _number(cache, "A"), await _number(cache, "G")) == (1, 2)


async def test_a_purged_items_number_is_never_given_to_another(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="A", source="local", external_id=None, title="a")
    await cache.upsert_item(id="B", source="local", external_id=None, title="b", archived=True)
    await cache.delete_archived_items(["B"])
    await cache.upsert_item(id="C", source="local", external_id=None, title="c")
    assert await _number(cache, "C") == 3
    assert await item_id_by_number(cache._db, 2) is None


async def test_a_placeholder_for_an_unsynced_item_is_numbered_too(cache: UnifiedCache) -> None:
    await cache.ensure_placeholder(
        id="P", source="github", external_id="o/r#9", title="#9", external_url=None
    )
    assert await _number(cache, "P") == 1


async def test_rerunning_the_migration_numbers_an_unnumbered_item_after_the_rest(
    cache: UnifiedCache,
) -> None:
    await cache.upsert_item(id="new", source="local", external_id=None, title="n")
    db = cache._db
    await db.execute(
        "INSERT INTO items (id, source, external_id, title, body, is_task, done, "
        "assigned_to_me, archived, created_at, updated_at) VALUES "
        "('old', 'local', 'old', 'o', '', 0, 0, 0, 0, '2020-01-01T00:00:00+00:00', "
        "'2020-01-01T00:00:00+00:00')"
    )
    await db.execute("DELETE FROM _schema_version WHERE version >= 70")
    await cache.migrate()
    # Numbers already given stay; one stored before numbering existed takes the next one.
    assert (await _number(cache, "new"), await _number(cache, "old")) == (1, 2)
    await cache.upsert_item(id="next", source="local", external_id=None, title="x")
    assert await _number(cache, "next") == 3


async def test_every_number_a_long_note_quotes_is_looked_up(cache: UnifiedCache) -> None:
    for n in range(501):
        await cache.upsert_item(id=f"I{n}", source="local", external_id=None, title=f"t{n}")
    found = await cache.find_item_ids_by_number(list(range(1, 502)))
    assert len(found) == 501
    assert found[501] == "I500"
