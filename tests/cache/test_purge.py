"""Removing an item for good is all or nothing across its dependent rows."""

from __future__ import annotations

import pytest

from notesmcp.cache._purge import _DEPENDENT_TABLES
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ConflictError
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.sqlite_only(reason="makes the purge fail with a SQLite trigger")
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
    with pytest.raises(ConflictError, match="disk full"):
        await cache.delete_archived_items(["A"])
    assert await cache.get_item_row("A") is not None
    assert (await cache.get_tag_names_for_items(["A"])).get("A") == ["t"]
    assert await cache.list_blockers(item_id="A") == ["B"]


@pytest.mark.parametrize(
    ("table", "insert"),
    [
        (
            "item_plans",
            "INSERT INTO item_plans (item_id, plan_date, evening, set_at) "
            "VALUES ('A', '2026-12-01', 0, 'now')",
        ),
        (
            "item_recurrence",
            "INSERT INTO item_recurrence (item_id, rule, set_at) VALUES ('A', 'daily', 'now')",
        ),
        (
            "item_recurrence_spawn",
            "INSERT INTO item_recurrence_spawn (item_id, next_id, at) VALUES ('A', 'N', 'now')",
        ),
    ],
)
async def test_a_purged_item_leaves_no_row_in_a_side_table(
    cache: UnifiedCache, table: str, insert: str
) -> None:
    await cache.upsert_item(id="A", source="local", external_id=None, title="a", archived=True)
    async with cache.connect() as conn:
        await conn.execute(insert)
    deleted, _, _ = await cache.delete_archived_items(["A"])
    assert deleted == ["A"]
    sql = f"SELECT COUNT(*) FROM {table} WHERE item_id = 'A'"
    async with cache.connect() as conn, conn.execute(sql) as cur:
        assert (await cur.fetchone())[0] == 0


async def test_a_purged_item_has_no_plan_up_to_today(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="A", source="local", external_id=None, title="a", archived=True)
    await cache.set_plan("A", "2026-12-01")
    await cache.delete_archived_items(["A"])
    assert await cache.get_plans(up_to="2026-12-05") == {}


# Tables keyed by an item id that a purge deliberately leaves: the change log is history, and
# record links and the archiving date go with the item through ON DELETE CASCADE.
_KEPT_OR_CASCADED = {
    ("item_changes", "item_id"),
    ("record_item_links", "item_id"),
    ("item_archived_at", "item_id"),
    ("item_numbers", "item_id"),
    # forget_items blanks a started run and deletes one that never started.
    ("automation_agent_runs", "item_id"),
}


@pytest.mark.sqlite_only(
    reason="reads SQLite's catalog; the schema parity test checks Postgres has the same schema"
)
async def test_every_table_keyed_by_item_id_is_purged(cache: UnifiedCache) -> None:
    async with cache.connect() as conn:
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE '%fts%' "
            "AND name NOT LIKE 'items_search%' AND name NOT LIKE '_legacy%'"
        ) as cur:
            tables = [str(r[0]) async for r in cur]
        keyed = set()
        for table in tables:
            async with conn.execute(f"PRAGMA table_info({table})") as cur:
                for row in [r async for r in cur]:
                    if str(row[1]) == "item_id":
                        keyed.add((table, "item_id"))
    assert keyed - _KEPT_OR_CASCADED <= set(_DEPENDENT_TABLES)


async def test_removing_a_source_past_one_chunk_takes_every_item_and_its_rows(
    cache: UnifiedCache,
) -> None:
    count = 1201  # three chunks of ids
    tag_id = await cache.upsert_tag(id="T", name="t")
    for n in range(count):
        await cache.upsert_item(id=f"g{n}", source="github", external_id=f"r#{n}", title=f"{n}")
    await cache.upsert_item(id="kid", source="local", external_id=None, title="kid")
    await cache.add_item_tag(item_id="g1200", tag_id=tag_id)
    async with cache.connect() as conn:
        await conn.execute("UPDATE items SET parent_item_id = 'g700' WHERE id = 'kid'")
        await conn.execute(
            "INSERT INTO attachments (id, item_id, file_name, mime_type, size_bytes, stored_name,"
            " added_by, created_at) VALUES ('a1', 'g1100', 'f.txt', 'text/plain', 1, 'blob1',"
            " 'me', 'now')"
        )
    gone, files = await cache.remove_source_items("github")
    assert len(gone) == count
    assert files == ["blob1"]
    async with cache.connect() as conn:
        for sql in (
            "SELECT COUNT(*) FROM items WHERE source = 'github'",
            "SELECT COUNT(*) FROM item_tags",
            "SELECT COUNT(*) FROM attachments",
            "SELECT COUNT(*) FROM items WHERE parent_item_id IS NOT NULL",
        ):
            async with conn.execute(sql) as cur:
                assert (await cur.fetchone())[0] == 0, sql
