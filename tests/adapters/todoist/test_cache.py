"""Tests for the Todoist adapter's cache layer."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.todoist.cache import _Cache

pytestmark = pytest.mark.asyncio


async def test_open_close_idempotent(tmp_path: Path) -> None:
    cache = _Cache(path=tmp_path / "td.db")
    await cache.open()
    await cache.close()
    await cache.close()  # double-close ok


async def test_migrate_records_version(tmp_path: Path) -> None:
    cache = _Cache(path=tmp_path / "td.db")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == [1]
        await cache.migrate()
        assert await cache.schema_versions() == [1]  # idempotent
    finally:
        await cache.close()


async def _open(tmp_path: Path) -> _Cache:
    c = _Cache(path=tmp_path / "td.db")
    await c.open()
    await c.migrate()
    return c


async def test_upsert_get_item(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_item(
            {
                "id": "i1",
                "td_id": "td-1",
                "title": "t",
                "body": "",
                "state": "open",
                "closed_at": None,
                "due_at": None,
                "snoozed_until": None,
                "project_id": None,
                "priority": 1,
                "created_at": "2026-05-19T00:00:00+00:00",
                "updated_at": "2026-05-19T00:00:00+00:00",
                "archived": 0,
            }
        )
        row = await c.get_item_row("i1")
        assert row is not None
        assert row["title"] == "t"
        assert await c.get_item_id_by_external_id("td-1") == "i1"
    finally:
        await c.close()


async def test_set_item_archived(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_item(
            {
                "id": "i1",
                "td_id": "td-1",
                "title": "t",
                "body": "",
                "state": "open",
                "closed_at": None,
                "due_at": None,
                "snoozed_until": None,
                "project_id": None,
                "priority": 1,
                "created_at": "2026-05-19T00:00:00+00:00",
                "updated_at": "2026-05-19T00:00:00+00:00",
                "archived": 0,
            }
        )
        await c.set_item_archived("i1", True)
        row = await c.get_item_row("i1")
        assert row["archived"] == 1
    finally:
        await c.close()


async def test_upsert_project_with_parent(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_project(
            {
                "id": "p1",
                "td_id": "tp-1",
                "name": "P1",
                "parent_id": None,
                "archived": 0,
                "created_at": "2026-05-19T00:00:00+00:00",
                "updated_at": "2026-05-19T00:00:00+00:00",
            }
        )
        await c.upsert_project(
            {
                "id": "p2",
                "td_id": "tp-2",
                "name": "P2",
                "parent_id": "p1",
                "archived": 0,
                "created_at": "2026-05-19T00:00:00+00:00",
                "updated_at": "2026-05-19T00:00:00+00:00",
            }
        )
        assert await c.get_project_td_id("p2") == "tp-2"
        assert await c.get_project_id_by_external_id("tp-1") == "p1"
    finally:
        await c.close()


async def test_upsert_tag_synthetic_allows_null_td_id(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_tag({"id": "td-tag-p1", "td_id": None, "name": "p1"})
        await c.upsert_tag({"id": "td-tag-p2", "td_id": None, "name": "p2"})
        assert await c.get_tag_id_by_name("p1") == "td-tag-p1"
        assert await c.get_tag_name("td-tag-p2") == "p2"
    finally:
        await c.close()


async def test_set_item_tag_ids_replaces_set(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_item(
            {
                "id": "i1",
                "td_id": "td-1",
                "title": "t",
                "body": "",
                "state": "open",
                "closed_at": None,
                "due_at": None,
                "snoozed_until": None,
                "project_id": None,
                "priority": 1,
                "created_at": "2026-05-19T00:00:00+00:00",
                "updated_at": "2026-05-19T00:00:00+00:00",
                "archived": 0,
            }
        )
        await c.upsert_tag({"id": "t1", "td_id": "td-l1", "name": "bug"})
        await c.upsert_tag({"id": "t2", "td_id": "td-l2", "name": "urgent"})
        await c.set_item_tag_ids("i1", {"t1", "t2"})
        assert await c.get_item_tag_ids("i1") == frozenset({"t1", "t2"})
        await c.set_item_tag_ids("i1", {"t1"})
        assert await c.get_item_tag_ids("i1") == frozenset({"t1"})
    finally:
        await c.close()


async def test_dependencies_with_source(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        for n in (1, 2):
            await c.upsert_item(
                {
                    "id": f"i{n}",
                    "td_id": f"td-{n}",
                    "title": f"t{n}",
                    "body": "",
                    "state": "open",
                    "closed_at": None,
                    "due_at": None,
                    "snoozed_until": None,
                    "project_id": None,
                    "priority": 1,
                    "created_at": "2026-05-19T00:00:00+00:00",
                    "updated_at": "2026-05-19T00:00:00+00:00",
                    "archived": 0,
                }
            )
        await c.add_dependency("i1", "i2", source="user")
        assert await c.list_blockers("i2") == ["i1"]
        assert await c.list_blocked_by("i1") == ["i2"]
        await c.remove_dependency("i1", "i2")
        assert await c.list_blockers("i2") == []
        # subtask-source dep
        await c.add_dependency("i1", "i2", source="subtask")
        await c.remove_subtask_dependencies("i2")
        assert await c.list_blockers("i2") == []
    finally:
        await c.close()


async def test_find_item_rows_archive_and_done_filters(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        for n, archived, state in ((1, 0, "open"), (2, 1, "open"), (3, 0, "closed")):
            await c.upsert_item(
                {
                    "id": f"i{n}",
                    "td_id": f"td-{n}",
                    "title": f"t{n}",
                    "body": "",
                    "state": state,
                    "closed_at": None,
                    "due_at": None,
                    "snoozed_until": None,
                    "project_id": None,
                    "priority": 1,
                    "created_at": "2026-05-19T00:00:00+00:00",
                    "updated_at": "2026-05-19T00:00:00+00:00",
                    "archived": archived,
                }
            )
        # Default: excludes archived
        rows = await c.find_item_rows()
        ids = {r["id"] for r in rows}
        assert ids == {"i1", "i3"}
        # done=False excludes closed
        rows = await c.find_item_rows(done=False)
        ids = {r["id"] for r in rows}
        assert ids == {"i1"}
    finally:
        await c.close()


async def test_search_item_rows_uses_fts(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_item(
            {
                "id": "i1",
                "td_id": "td-1",
                "title": "redis migration",
                "body": "",
                "state": "open",
                "closed_at": None,
                "due_at": None,
                "snoozed_until": None,
                "project_id": None,
                "priority": 1,
                "created_at": "2026-05-19T00:00:00+00:00",
                "updated_at": "2026-05-19T00:00:00+00:00",
                "archived": 0,
            }
        )
        await c.upsert_item(
            {
                "id": "i2",
                "td_id": "td-2",
                "title": "postgres tuning",
                "body": "",
                "state": "open",
                "closed_at": None,
                "due_at": None,
                "snoozed_until": None,
                "project_id": None,
                "priority": 1,
                "created_at": "2026-05-19T00:00:00+00:00",
                "updated_at": "2026-05-19T00:00:00+00:00",
                "archived": 0,
            }
        )
        rows = await c.search_item_rows("redis", limit=10)
        assert [r["id"] for r in rows] == ["i1"]
    finally:
        await c.close()


async def test_sync_state_round_trip(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        assert await c.get_sync_state("sync_token") is None
        await c.set_sync_state("sync_token", "abc123")
        assert await c.get_sync_state("sync_token") == "abc123"
    finally:
        await c.close()


async def test_list_project_rows_filters_archived(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_project(
            {
                "id": "p1",
                "td_id": "tp-1",
                "name": "P1",
                "parent_id": None,
                "archived": 0,
                "created_at": "2026-05-19T00:00:00+00:00",
                "updated_at": "2026-05-19T00:00:00+00:00",
            }
        )
        await c.upsert_project(
            {
                "id": "p2",
                "td_id": "tp-2",
                "name": "P2",
                "parent_id": None,
                "archived": 1,
                "created_at": "2026-05-19T00:00:00+00:00",
                "updated_at": "2026-05-19T00:00:00+00:00",
            }
        )
        assert {r["id"] for r in await c.list_project_rows()} == {"p1"}
        assert {r["id"] for r in await c.list_project_rows(include_archived=True)} == {"p1", "p2"}
    finally:
        await c.close()
