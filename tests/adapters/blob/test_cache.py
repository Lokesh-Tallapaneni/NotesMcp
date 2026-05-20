"""Tests for the blob adapter's cache layer."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.blob.cache import _Cache
from notesmcp.core.errors import ConflictError, CycleError, NotFoundError

pytestmark = pytest.mark.asyncio

_NOW = "2026-01-01T00:00:00+00:00"

_ITEM = {
    "id": "item-1",
    "title": "Test item",
    "body": "",
    "is_task": 0,
    "done": 0,
    "done_at": None,
    "due_at": None,
    "snoozed_until": None,
    "project_id": None,
    "created_at": _NOW,
    "updated_at": _NOW,
    "archived": 0,
}

_PROJECT = {
    "id": "proj-1",
    "name": "Project A",
    "parent_id": None,
    "archived": 0,
    "created_at": _NOW,
    "updated_at": _NOW,
}


async def _open(tmp_path: Path) -> _Cache:
    cache = _Cache(path=tmp_path / "blob.db")
    await cache.open()
    await cache.migrate()
    return cache


async def test_open_close_idempotent(tmp_path: Path) -> None:
    cache = _Cache(path=tmp_path / "blob.db")
    await cache.open()
    await cache.close()
    await cache.close()


async def test_migrate_records_version(tmp_path: Path) -> None:
    cache = _Cache(path=tmp_path / "blob.db")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == [1]
        await cache.migrate()
        assert await cache.schema_versions() == [1]
    finally:
        await cache.close()


# items ----------------------------------------------------------------------


async def test_create_and_get_item(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)
        row = await cache.get_item_row("item-1")
        assert row is not None
        assert row["title"] == "Test item"
    finally:
        await cache.close()


async def test_create_item_duplicate_raises_conflict(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)
        with pytest.raises(ConflictError):
            await cache.create_item(_ITEM)
    finally:
        await cache.close()


async def test_update_item(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)
        updated = {**_ITEM, "title": "Changed", "updated_at": "2026-06-01T00:00:00+00:00"}
        await cache.update_item(updated)
        row = await cache.get_item_row("item-1")
        assert row is not None
        assert row["title"] == "Changed"
    finally:
        await cache.close()


async def test_update_missing_item_raises_not_found(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        with pytest.raises(NotFoundError):
            await cache.update_item({**_ITEM, "id": "no-such"})
    finally:
        await cache.close()


async def test_archive_item_and_missing(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)
        await cache.archive_item("item-1")
        row = await cache.get_item_row("item-1")
        assert row is not None
        assert row["archived"] == 1
        with pytest.raises(NotFoundError):
            await cache.archive_item("ghost")
    finally:
        await cache.close()


# projects -------------------------------------------------------------------


async def test_create_project(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_project(_PROJECT)
        row = await cache.get_project_row("proj-1")
        assert row is not None
        assert row["name"] == "Project A"
    finally:
        await cache.close()


async def test_create_project_bad_parent_raises_not_found(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        bad = {**_PROJECT, "id": "proj-x", "parent_id": "nonexistent"}
        with pytest.raises(NotFoundError):
            await cache.create_project(bad)
    finally:
        await cache.close()


async def test_update_project_cycle_raises(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_project(_PROJECT)
        child = {**_PROJECT, "id": "proj-2", "parent_id": "proj-1"}
        await cache.create_project(child)
        # making proj-1 a child of proj-2 would form a cycle
        with pytest.raises(CycleError):
            await cache.update_project({**_PROJECT, "parent_id": "proj-2"})
    finally:
        await cache.close()


# tags -----------------------------------------------------------------------


async def test_get_or_create_tag_row_idempotent(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        t1 = await cache.get_or_create_tag_row("work")
        t2 = await cache.get_or_create_tag_row("work")
        assert t1["id"] == t2["id"]
        assert t1["name"] == "work"
    finally:
        await cache.close()


# item-tag membership --------------------------------------------------------


async def test_set_item_tag_ids_replaces_set(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)
        tag_a = await cache.get_or_create_tag_row("alpha")
        tag_b = await cache.get_or_create_tag_row("beta")
        tag_c = await cache.get_or_create_tag_row("gamma")

        await cache.set_item_tag_ids("item-1", {tag_a["id"], tag_b["id"]})
        assert await cache.get_item_tag_ids("item-1") == {tag_a["id"], tag_b["id"]}

        # replace with a different set
        await cache.set_item_tag_ids("item-1", {tag_c["id"]})
        assert await cache.get_item_tag_ids("item-1") == {tag_c["id"]}
    finally:
        await cache.close()


# dependencies ---------------------------------------------------------------


async def test_add_list_remove_dependency(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)
        item2 = {**_ITEM, "id": "item-2"}
        await cache.create_item(item2)

        await cache.add_dependency("item-1", "item-2")
        assert await cache.list_blockers("item-2") == ["item-1"]
        assert await cache.list_blocked_by("item-1") == ["item-2"]

        await cache.remove_dependency("item-1", "item-2")
        assert await cache.list_blockers("item-2") == []
        assert await cache.list_blocked_by("item-1") == []
    finally:
        await cache.close()


async def test_add_dependency_idempotent(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)
        item2 = {**_ITEM, "id": "item-2"}
        await cache.create_item(item2)
        await cache.add_dependency("item-1", "item-2")
        await cache.add_dependency("item-1", "item-2")  # no error
        assert await cache.list_blockers("item-2") == ["item-1"]
    finally:
        await cache.close()


async def test_has_dep_cycle_detects_cycle(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        for i in range(1, 4):
            await cache.create_item({**_ITEM, "id": f"item-{i}"})
        # chain: 1 blocks 2 blocks 3
        await cache.add_dependency("item-1", "item-2")
        await cache.add_dependency("item-2", "item-3")
        # adding item-3 blocks item-1 would cycle
        assert await cache.has_dep_cycle("item-3", "item-1") is True
        # adding item-1 blocks item-3 would not cycle (already blocked downstream)
        assert await cache.has_dep_cycle("item-1", "item-3") is False
    finally:
        await cache.close()


# filtered reads -------------------------------------------------------------


async def test_find_item_rows_exclude_archived_by_default(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)
        item2 = {**_ITEM, "id": "item-2"}
        await cache.create_item(item2)
        await cache.archive_item("item-2")

        rows = await cache.find_item_rows()
        ids = [r["id"] for r in rows]
        assert "item-1" in ids
        assert "item-2" not in ids

        rows_all = await cache.find_item_rows(include_archived=True)
        ids_all = [r["id"] for r in rows_all]
        assert "item-2" in ids_all
    finally:
        await cache.close()


async def test_find_item_rows_done_filter(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)
        done_item = {**_ITEM, "id": "item-done", "done": 1}
        await cache.create_item(done_item)

        not_done = await cache.find_item_rows(done=False)
        assert all(r["done"] == 0 for r in not_done)

        done_rows = await cache.find_item_rows(done=True)
        assert all(r["done"] == 1 for r in done_rows)
    finally:
        await cache.close()


async def test_find_item_rows_is_task_filter(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_item(_ITEM)  # is_task=0
        task_item = {**_ITEM, "id": "item-task", "is_task": 1}
        await cache.create_item(task_item)

        tasks = await cache.find_item_rows(is_task=True)
        assert all(r["is_task"] == 1 for r in tasks)

        non_tasks = await cache.find_item_rows(is_task=False)
        assert all(r["is_task"] == 0 for r in non_tasks)
    finally:
        await cache.close()


async def test_search_item_rows_fts(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        searchable = {**_ITEM, "id": "item-fts", "title": "Unique xylophone note"}
        await cache.create_item(searchable)
        await cache.create_item({**_ITEM, "id": "item-other", "title": "Unrelated entry"})

        results = await cache.search_item_rows("xylophone")
        assert len(results) == 1
        assert results[0]["id"] == "item-fts"
    finally:
        await cache.close()


async def test_list_project_rows_archive_filter(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.create_project(_PROJECT)
        archived_proj = {**_PROJECT, "id": "proj-archived", "name": "Old Project", "archived": 1}
        await cache.create_project(archived_proj)

        active = await cache.list_project_rows()
        assert all(p["archived"] == 0 for p in active)

        all_projs = await cache.list_project_rows(include_archived=True)
        assert any(p["archived"] == 1 for p in all_projs)
    finally:
        await cache.close()


# sync state -----------------------------------------------------------------


async def test_sync_state_round_trip(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        assert await cache.get_sync_state("cursor") is None
        await cache.set_sync_state("cursor", "abc123")
        assert await cache.get_sync_state("cursor") == "abc123"
        # upsert
        await cache.set_sync_state("cursor", "xyz999")
        assert await cache.get_sync_state("cursor") == "xyz999"
    finally:
        await cache.close()


# dump / load ----------------------------------------------------------------


async def test_dump_load_round_trip(tmp_path: Path) -> None:
    src = await _open(tmp_path)
    try:
        await src.create_project(_PROJECT)
        await src.create_item(_ITEM)
        item2 = {**_ITEM, "id": "item-2", "title": "Second item"}
        await src.create_item(item2)
        tag = await src.get_or_create_tag_row("urgent")
        await src.set_item_tag_ids("item-1", {tag["id"]})
        await src.add_dependency("item-1", "item-2")

        doc = await src.dump_all()
    finally:
        await src.close()

    dst = _Cache(path=tmp_path / "dst.db")
    await dst.open()
    await dst.migrate()
    try:
        await dst.load_all(doc)
        dst_doc = await dst.dump_all()
    finally:
        await dst.close()

    # compare sorted for stable equality
    def _sort(lst: list[dict[str, object]], key: str) -> list[dict[str, object]]:
        return sorted(lst, key=lambda d: d[key])  # type: ignore[return-value]

    assert _sort(dst_doc["projects"], "id") == _sort(doc["projects"], "id")
    assert _sort(dst_doc["tags"], "id") == _sort(doc["tags"], "id")
    assert _sort(dst_doc["dependencies"], "blocker_id") == _sort(doc["dependencies"], "blocker_id")
    # items: compare without tag_ids order sensitivity
    src_items = {d["id"]: sorted(d.get("tag_ids", [])) for d in doc["items"]}
    dst_items = {d["id"]: sorted(d.get("tag_ids", [])) for d in dst_doc["items"]}
    assert src_items == dst_items
