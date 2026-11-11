from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio

from notesmcp.adapters.github.cache import _Cache


@pytest_asyncio.fixture
async def cache(tmp_path: Path) -> AsyncIterator[_Cache]:
    c = _Cache(path=tmp_path / "gh.db")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_open_creates_file(tmp_path: Path) -> None:
    db = tmp_path / "gh.db"
    c = _Cache(path=db)
    await c.open()
    await c.migrate()
    assert db.exists()
    await c.close()


async def test_schema_version_one(cache: _Cache) -> None:
    assert await cache.schema_versions() == [1, 2]


async def test_migrate_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "gh.db"
    c = _Cache(path=db)
    await c.open()
    await c.migrate()
    await c.close()
    c2 = _Cache(path=db)
    await c2.open()
    await c2.migrate()
    assert await c2.schema_versions() == [1, 2]
    await c2.close()


async def test_upsert_and_get_item(cache: _Cache) -> None:
    row = {
        "id": "01ABC" + "X" * 21,
        "gh_number": 42,
        "title": "t",
        "body": "b",
        "state": "open",
        "closed_at": None,
        "due_at": None,
        "snoozed_until": None,
        "project_id": None,
        "created_at": "2026-05-18T00:00:00+00:00",
        "updated_at": "2026-05-18T00:00:00+00:00",
        "archived": 0,
        "etag": None,
    }
    await cache.upsert_item(row)
    fetched = await cache.get_item_row(row["id"])
    assert fetched is not None
    assert fetched["title"] == "t"
    assert fetched["gh_number"] == 42
    assert await cache.get_item_id_by_external_id(42) == row["id"]


async def test_set_item_archived(cache: _Cache) -> None:
    row = {
        "id": "01ABC" + "Y" * 21,
        "gh_number": 43,
        "title": "t",
        "body": "",
        "state": "open",
        "closed_at": None,
        "due_at": None,
        "snoozed_until": None,
        "project_id": None,
        "created_at": "2026-05-18T00:00:00+00:00",
        "updated_at": "2026-05-18T00:00:00+00:00",
        "archived": 0,
        "etag": None,
    }
    await cache.upsert_item(row)
    await cache.set_item_archived(row["id"], True)
    fetched = await cache.get_item_row(row["id"])
    assert fetched is not None
    assert fetched["archived"] == 1


async def test_tags_and_item_tags(cache: _Cache) -> None:
    await cache.upsert_tag({"id": "T1", "gh_label_id": 11, "name": "bug"})
    await cache.upsert_tag({"id": "T2", "gh_label_id": 12, "name": "urgent"})
    item_id = "01ABC" + "Z" * 21
    await cache.upsert_item(
        {
            "id": item_id,
            "gh_number": 50,
            "title": "x",
            "body": "",
            "state": "open",
            "closed_at": None,
            "due_at": None,
            "snoozed_until": None,
            "project_id": None,
            "created_at": "2026-05-18T00:00:00+00:00",
            "updated_at": "2026-05-18T00:00:00+00:00",
            "archived": 0,
            "etag": None,
        }
    )
    await cache.set_item_tag_ids(item_id, {"T1", "T2"})
    assert await cache.get_item_tag_ids(item_id) == frozenset({"T1", "T2"})
    await cache.set_item_tag_ids(item_id, {"T2"})
    assert await cache.get_item_tag_ids(item_id) == frozenset({"T2"})
    assert await cache.get_tag_id_by_name("bug") == "T1"


async def test_upsert_project(cache: _Cache) -> None:
    await cache.upsert_project(
        {
            "id": "P1",
            "gh_milestone_id": 7,
            "name": "v2",
            "parent_id": None,
            "archived": 0,
            "created_at": "2026-05-18T00:00:00+00:00",
            "updated_at": "2026-05-18T00:00:00+00:00",
        }
    )
    assert await cache.get_project_id_by_external_id(7) == "P1"
    assert await cache.get_project_gh_id("P1") == 7


async def test_dependencies_local(cache: _Cache) -> None:
    # Create two items first
    for i, gh in [("A", 1), ("B", 2)]:
        await cache.upsert_item(
            {
                "id": i,
                "gh_number": gh,
                "title": i,
                "body": "",
                "state": "open",
                "closed_at": None,
                "due_at": None,
                "snoozed_until": None,
                "project_id": None,
                "created_at": "2026-05-18T00:00:00+00:00",
                "updated_at": "2026-05-18T00:00:00+00:00",
                "archived": 0,
                "etag": None,
            }
        )
    await cache.add_dependency("A", "B")
    assert await cache.list_blockers("B") == ["A"]
    assert await cache.list_blocked_by("A") == ["B"]
    assert await cache.has_dep_cycle("B", "A") is True
    await cache.remove_dependency("A", "B")
    assert await cache.list_blockers("B") == []


async def test_find_items_filters_archived(cache: _Cache) -> None:
    base = {
        "body": "",
        "state": "open",
        "closed_at": None,
        "due_at": None,
        "snoozed_until": None,
        "project_id": None,
        "created_at": "2026-05-18T00:00:00+00:00",
        "updated_at": "2026-05-18T00:00:00+00:00",
        "etag": None,
    }
    await cache.upsert_item({**base, "id": "L", "gh_number": 1, "title": "live", "archived": 0})
    await cache.upsert_item({**base, "id": "D", "gh_number": 2, "title": "dead", "archived": 1})
    rows = await cache.find_item_rows()
    ids = {r["id"] for r in rows}
    assert "L" in ids
    assert "D" not in ids


async def test_find_items_is_task_false_returns_empty(cache: _Cache) -> None:
    rows = await cache.find_item_rows(is_task=False)
    assert rows == []


async def test_search_fts(cache: _Cache) -> None:
    base = {
        "body": "",
        "state": "open",
        "closed_at": None,
        "due_at": None,
        "snoozed_until": None,
        "project_id": None,
        "created_at": "2026-05-18T00:00:00+00:00",
        "updated_at": "2026-05-18T00:00:00+00:00",
        "archived": 0,
        "etag": None,
    }
    await cache.upsert_item({**base, "id": "A", "gh_number": 1, "title": "buy groceries"})
    await cache.upsert_item({**base, "id": "B", "gh_number": 2, "title": "no match"})
    rows = await cache.search_item_rows("groceries")
    ids = {r["id"] for r in rows}
    assert "A" in ids
    assert "B" not in ids


async def test_last_sync_at_round_trip(cache: _Cache) -> None:
    assert await cache.get_sync_state("last_sync_at") is None
    await cache.set_sync_state("last_sync_at", "2026-05-18T12:00:00+00:00")
    assert await cache.get_sync_state("last_sync_at") == "2026-05-18T12:00:00+00:00"


async def test_list_project_rows_excludes_archived(cache: _Cache) -> None:
    base = {
        "parent_id": None,
        "created_at": "2026-05-18T00:00:00+00:00",
        "updated_at": "2026-05-18T00:00:00+00:00",
    }
    await cache.upsert_project(
        {**base, "id": "P1", "gh_milestone_id": 1, "name": "alive", "archived": 0}
    )
    await cache.upsert_project(
        {**base, "id": "P2", "gh_milestone_id": 2, "name": "dead", "archived": 1}
    )
    names = [p["name"] for p in await cache.list_project_rows()]
    assert "alive" in names
    assert "dead" not in names
    names_all = [p["name"] for p in await cache.list_project_rows(include_archived=True)]
    assert "dead" in names_all
