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
        await c.upsert_item({
            "id": "i1", "td_id": "td-1", "title": "t", "body": "",
            "state": "open", "closed_at": None,
            "due_at": None, "snoozed_until": None,
            "project_id": None, "priority": 1,
            "created_at": "2026-05-19T00:00:00+00:00",
            "updated_at": "2026-05-19T00:00:00+00:00",
            "archived": 0,
        })
        row = await c.get_item_row("i1")
        assert row is not None
        assert row["title"] == "t"
        assert await c.get_item_id_by_td_id("td-1") == "i1"
    finally:
        await c.close()


async def test_set_item_archived(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_item({
            "id": "i1", "td_id": "td-1", "title": "t", "body": "",
            "state": "open", "closed_at": None,
            "due_at": None, "snoozed_until": None,
            "project_id": None, "priority": 1,
            "created_at": "2026-05-19T00:00:00+00:00",
            "updated_at": "2026-05-19T00:00:00+00:00",
            "archived": 0,
        })
        await c.set_item_archived("i1", True)
        row = await c.get_item_row("i1")
        assert row["archived"] == 1
    finally:
        await c.close()


async def test_upsert_project_with_parent(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_project({
            "id": "p1", "td_id": "tp-1", "name": "P1", "parent_id": None,
            "archived": 0,
            "created_at": "2026-05-19T00:00:00+00:00",
            "updated_at": "2026-05-19T00:00:00+00:00",
        })
        await c.upsert_project({
            "id": "p2", "td_id": "tp-2", "name": "P2", "parent_id": "p1",
            "archived": 0,
            "created_at": "2026-05-19T00:00:00+00:00",
            "updated_at": "2026-05-19T00:00:00+00:00",
        })
        assert await c.get_project_td_id("p2") == "tp-2"
        assert await c.get_project_id_by_td_id("tp-1") == "p1"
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
        await c.upsert_item({
            "id": "i1", "td_id": "td-1", "title": "t", "body": "",
            "state": "open", "closed_at": None,
            "due_at": None, "snoozed_until": None,
            "project_id": None, "priority": 1,
            "created_at": "2026-05-19T00:00:00+00:00",
            "updated_at": "2026-05-19T00:00:00+00:00",
            "archived": 0,
        })
        await c.upsert_tag({"id": "t1", "td_id": "td-l1", "name": "bug"})
        await c.upsert_tag({"id": "t2", "td_id": "td-l2", "name": "urgent"})
        await c.set_item_tag_ids("i1", {"t1", "t2"})
        assert await c.get_item_tag_ids("i1") == frozenset({"t1", "t2"})
        await c.set_item_tag_ids("i1", {"t1"})
        assert await c.get_item_tag_ids("i1") == frozenset({"t1"})
    finally:
        await c.close()
