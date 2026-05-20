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
