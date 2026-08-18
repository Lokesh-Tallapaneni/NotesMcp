"""Tests for the Azure DevOps adapter's cache layer."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.azure.cache import _Cache

pytestmark = pytest.mark.asyncio


async def _open(tmp_path: Path) -> _Cache:
    cache = _Cache(path=tmp_path / "az.db")
    await cache.open()
    await cache.migrate()
    return cache


def _item_row(
    *,
    id: str = "item-1",
    az_id: int = 101,
    title: str = "My task",
    body: str = "",
    state: str = "open",
    done: int = 0,
    closed_at: str | None = None,
    due_at: str | None = None,
    snoozed_until: str | None = None,
    project_id: str | None = None,
    created_at: str = "2026-01-01T00:00:00+00:00",
    updated_at: str = "2026-01-01T00:00:00+00:00",
    archived: int = 0,
) -> dict:
    return dict(
        id=id,
        az_id=az_id,
        title=title,
        body=body,
        state=state,
        done=done,
        closed_at=closed_at,
        due_at=due_at,
        snoozed_until=snoozed_until,
        project_id=project_id,
        created_at=created_at,
        updated_at=updated_at,
        archived=archived,
    )


async def test_open_close_idempotent(tmp_path: Path) -> None:
    cache = _Cache(path=tmp_path / "az.db")
    await cache.open()
    await cache.close()
    await cache.close()


async def test_migrate_records_version(tmp_path: Path) -> None:
    cache = _Cache(path=tmp_path / "az.db")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == [1]
        await cache.migrate()
        assert await cache.schema_versions() == [1]
    finally:
        await cache.close()


async def test_upsert_and_get_item(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        row = _item_row(id="i1", az_id=42, title="Hello")
        await cache.upsert_item(row)
        got = await cache.get_item_row("i1")
        assert got is not None
        assert got["title"] == "Hello"
        assert got["az_id"] == 42

        # upsert updates
        await cache.upsert_item({**row, "title": "Updated"})
        got2 = await cache.get_item_row("i1")
        assert got2 is not None
        assert got2["title"] == "Updated"
    finally:
        await cache.close()


async def test_get_item_id_by_external_id(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.upsert_item(_item_row(id="i2", az_id=99))
        assert await cache.get_item_id_by_external_id(99) == "i2"
        assert await cache.get_item_id_by_external_id(0) is None
    finally:
        await cache.close()


async def test_set_item_archived(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.upsert_item(_item_row(id="i3", az_id=7, archived=0))
        await cache.set_item_archived("i3", True)
        got = await cache.get_item_row("i3")
        assert got is not None
        assert got["archived"] == 1
    finally:
        await cache.close()


async def test_delete_item(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.upsert_item(_item_row(id="i4", az_id=8))
        assert await cache.get_item_row("i4") is not None
        await cache.delete_item("i4")
        assert await cache.get_item_row("i4") is None
    finally:
        await cache.close()


async def test_upsert_project_with_parent_and_lookups(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        parent = dict(
            id="p0",
            az_node_id=1,
            az_path="\\Root",
            name="Root",
            parent_id=None,
            archived=0,
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        child = dict(
            id="p1",
            az_node_id=2,
            az_path="\\Root\\Sub",
            name="Sub",
            parent_id="p0",
            archived=0,
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-02T00:00:00+00:00",
        )
        await cache.upsert_project(parent)
        await cache.upsert_project(child)

        assert await cache.get_project_id_by_external_id(2) == "p1"
        assert await cache.get_project_az_path("p1") == "\\Root\\Sub"
        assert await cache.get_project_az_node_id("p1") == 2
        assert await cache.get_project_id_by_external_id(999) is None
    finally:
        await cache.close()


async def test_upsert_tag_and_lookups(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.upsert_tag({"id": "t1", "name": "bug"})
        assert await cache.get_tag_id_by_name("bug") == "t1"
        assert await cache.get_tag_name("t1") == "bug"
        assert await cache.get_tag_id_by_name("missing") is None

        # upsert rename
        await cache.upsert_tag({"id": "t1", "name": "bug-renamed"})
        assert await cache.get_tag_name("t1") == "bug-renamed"
    finally:
        await cache.close()


async def test_set_item_tag_ids_replaces_set(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.upsert_item(_item_row(id="i5", az_id=55))
        for tid, name in [("t1", "alpha"), ("t2", "beta"), ("t3", "gamma")]:
            await cache.upsert_tag({"id": tid, "name": name})

        await cache.set_item_tag_ids("i5", {"t1", "t2"})
        assert await cache.get_item_tag_ids("i5") == frozenset({"t1", "t2"})

        # replace with a different set
        await cache.set_item_tag_ids("i5", {"t3"})
        assert await cache.get_item_tag_ids("i5") == frozenset({"t3"})

        # clear
        await cache.set_item_tag_ids("i5", set())
        assert await cache.get_item_tag_ids("i5") == frozenset()
    finally:
        await cache.close()


async def test_dependency_add_list_remove(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.upsert_item(_item_row(id="a", az_id=1))
        await cache.upsert_item(_item_row(id="b", az_id=2))
        await cache.upsert_item(_item_row(id="c", az_id=3))

        await cache.add_dependency("a", "b")
        await cache.add_dependency("a", "c")
        # idempotent
        await cache.add_dependency("a", "b")

        assert await cache.list_blocked_by("a") == ["b", "c"]
        assert await cache.list_blockers("b") == ["a"]
        assert await cache.list_blockers("c") == ["a"]

        await cache.remove_dependency("a", "b")
        assert await cache.list_blocked_by("a") == ["c"]
    finally:
        await cache.close()


async def test_has_dep_cycle(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        for i, az in [("x", 10), ("y", 11), ("z", 12)]:
            await cache.upsert_item(_item_row(id=i, az_id=az))
        await cache.add_dependency("x", "y")
        await cache.add_dependency("y", "z")

        # z→x would close the cycle
        assert await cache.has_dep_cycle("z", "x") is True
        # x→z does not cycle (x already blocks y→z, adding x→z is no cycle from x's perspective)
        assert await cache.has_dep_cycle("x", "z") is False
    finally:
        await cache.close()


async def test_find_item_rows_archive_and_done_filters(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.upsert_item(_item_row(id="act", az_id=20, done=0, archived=0))
        await cache.upsert_item(_item_row(id="don", az_id=21, done=1, archived=0))
        await cache.upsert_item(_item_row(id="arc", az_id=22, done=0, archived=1))

        ids = lambda rows: {r["id"] for r in rows}  # noqa: E731

        all_rows = await cache.find_item_rows(include_archived=True, include_snoozed=True)
        assert ids(all_rows) == {"act", "don", "arc"}

        active_rows = await cache.find_item_rows(include_snoozed=True)
        assert ids(active_rows) == {"act", "don"}

        done_rows = await cache.find_item_rows(done=True, include_snoozed=True)
        assert ids(done_rows) == {"don"}

        undone_rows = await cache.find_item_rows(done=False, include_snoozed=True)
        assert ids(undone_rows) == {"act"}

        # is_task=False short-circuits to empty
        assert await cache.find_item_rows(is_task=False) == []
    finally:
        await cache.close()


async def test_search_item_rows_fts(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await cache.upsert_item(_item_row(id="s1", az_id=30, title="Fix login bug"))
        await cache.upsert_item(_item_row(id="s2", az_id=31, title="Update documentation"))
        await cache.upsert_item(_item_row(id="s3", az_id=32, title="Fix crash", archived=1))

        results = await cache.search_item_rows("Fix")
        ids = {r["id"] for r in results}
        # archived item excluded; active fix item included
        assert "s1" in ids
        assert "s3" not in ids
    finally:
        await cache.close()


async def test_sync_state_round_trip(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        assert await cache.get_sync_state("last_sync_at") is None

        await cache.set_sync_state("last_sync_at", "2026-05-20T00:00:00+00:00")
        assert await cache.get_sync_state("last_sync_at") == "2026-05-20T00:00:00+00:00"

        # upsert updates value
        await cache.set_sync_state("last_sync_at", "2026-05-21T00:00:00+00:00")
        assert await cache.get_sync_state("last_sync_at") == "2026-05-21T00:00:00+00:00"
    finally:
        await cache.close()


async def test_list_project_rows_archive_filter(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:

        def _proj(id: str, az_node_id: int, name: str, archived: int) -> dict:
            return dict(
                id=id,
                az_node_id=az_node_id,
                az_path=f"\\{name}",
                name=name,
                parent_id=None,
                archived=archived,
                created_at="2026-01-01T00:00:00+00:00",
                updated_at="2026-01-01T00:00:00+00:00",
            )

        await cache.upsert_project(_proj("p1", 1, "Alpha", 0))
        await cache.upsert_project(_proj("p2", 2, "Beta", 1))

        active = await cache.list_project_rows()
        assert [r["id"] for r in active] == ["p1"]

        all_projs = await cache.list_project_rows(include_archived=True)
        assert {r["id"] for r in all_projs} == {"p1", "p2"}
    finally:
        await cache.close()
