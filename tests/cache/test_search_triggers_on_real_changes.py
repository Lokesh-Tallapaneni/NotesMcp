"""The search index is rebuilt only when a column it holds really changed (S17-05).

A sync that only completes, snoozes or re-dates an item still names title, body and
raw_payload in its upsert; the triggers re-indexed the whole document (porter tokens, tags,
project, trigrams) on every such write.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

pytestmark = pytest.mark.sqlite_only(reason="reads SQLite's statement trace")


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "t.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _rows_changed(cache: UnifiedCache, **changes: object) -> int:
    """Rows one upsert of the item changes, those changed by its triggers included."""

    async def total() -> int:
        # Counted per connection: read on the writer, which a block runs on.
        async with cache.transaction():
            row = await cache._db.fetch_one("SELECT total_changes()")
        return int(row[0]) if row is not None else 0

    before = await total()
    await cache.upsert_item(
        id="i1",
        source="local",
        external_id=None,
        **{"title": "Pay rent", "body": "by Friday", "is_task": True, **changes},  # type: ignore[arg-type]
    )
    return await total() - before


async def test_a_status_only_change_leaves_the_search_index_alone(cache: UnifiedCache) -> None:
    await cache.upsert_item(
        id="i1", source="local", external_id=None, title="Pay rent", body="by Friday", is_task=True
    )
    status_only = await _rows_changed(cache, done=True)
    retitled = await _rows_changed(cache, done=True, title="Pay the rent")
    # The title change rewrites the search rows too; completing the task changes only the item.
    assert status_only < retitled
    assert [r["id"] for r in await cache.search_item_rows("the rent", limit=5)] == ["i1"]
    assert [r["id"] for r in await cache.search_item_rows("Friday", limit=5)] == ["i1"]


async def test_each_search_trigger_skips_an_unchanged_title_and_body(cache: UnifiedCache) -> None:
    """The comparison above would pass with one of the two triggers (the main index or the title
    index) still firing on unchanged text. A status upsert that names title and body unchanged
    changes exactly as many rows as an UPDATE that names neither (CodeRabbit on #241)."""
    await cache.upsert_item(
        id="i1", source="local", external_id=None, title="Pay rent", body="by Friday", is_task=True
    )

    async def changed_by(statement: str) -> int:
        async with cache.transaction():
            before = await cache._db.fetch_one("SELECT total_changes()")
            await cache._db.execute(statement, ("i1",))
            after = await cache._db.fetch_one("SELECT total_changes()")
        assert before is not None and after is not None
        return int(after[0]) - int(before[0])

    bare = await changed_by("UPDATE items SET done = 1 WHERE id = ?")
    named = await changed_by(
        "UPDATE items SET done = 0, title = title, body = body, raw_payload = raw_payload "
        "WHERE id = ?"
    )
    assert named == bare
