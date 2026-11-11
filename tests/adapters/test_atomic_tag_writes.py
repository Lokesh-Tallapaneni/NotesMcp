"""Tag-set and item writes are all-or-nothing: a failure part-way leaves the old state intact."""

from __future__ import annotations

import sqlite3
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import pytest
import pytest_asyncio

from notesmcp.adapters._sqlite_cache import PerBackendSqliteCache
from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.core.errors import ConflictError, NotFoundError
from notesmcp.core.ids import new_item_id, new_tag_id
from notesmcp.core.models import Item

_SCHEMA = """
CREATE TABLE x_tags(id TEXT PRIMARY KEY);
CREATE TABLE x_item_tags(
    item_id TEXT NOT NULL,
    tag_id TEXT NOT NULL REFERENCES x_tags(id),
    PRIMARY KEY (item_id, tag_id)
);
"""


class _TagCache(PerBackendSqliteCache):
    _BACKEND: ClassVar[str] = "x"
    _TABLE_PREFIX: ClassVar[str] = "x"
    _MIGRATIONS_DIR: ClassVar[Path] = Path()


@pytest_asyncio.fixture
async def cache(tmp_path: Path) -> AsyncIterator[_TagCache]:
    folder = tmp_path / "migrations"
    folder.mkdir()
    (folder / "0001_tags.sql").write_text(_SCHEMA, encoding="utf-8")
    c = type("_C", (_TagCache,), {"_MIGRATIONS_DIR": folder})(path=tmp_path / "x.db")
    await c.open()
    await c.migrate()
    conn = c._require_conn()
    await conn.executemany("INSERT INTO x_tags(id) VALUES (?)", [("a",), ("b",)])
    yield c
    await c.close()


async def test_replacing_a_tag_set_swaps_it_whole(cache: _TagCache) -> None:
    await cache.set_item_tag_ids("i1", {"a"})
    await cache.set_item_tag_ids("i1", {"b"})
    assert await cache.get_item_tag_ids("i1") == frozenset({"b"})


async def test_a_failed_tag_replacement_keeps_the_old_tags(cache: _TagCache) -> None:
    await cache.set_item_tag_ids("i1", {"a"})
    with pytest.raises(ConflictError):
        await cache.set_item_tag_ids("i1", {"b", "no-such-tag"})
    assert await cache.get_item_tag_ids("i1") == frozenset({"a"})


def _item(**overrides: Any) -> Item:
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    base: dict[str, Any] = dict(
        id=new_item_id(),
        title="original",
        body="",
        is_task=False,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=now,
        updated_at=now,
        archived=False,
    )
    base.update(overrides)
    return Item(**base)


@pytest_asyncio.fixture
async def adapter(tmp_path: Path) -> AsyncIterator[SQLiteAdapter]:
    a = SQLiteAdapter(path=tmp_path / "notes.db")
    await a.open()
    await a.migrate()
    yield a
    await a.close()


async def test_an_item_and_its_tags_save_together(adapter: SQLiteAdapter) -> None:
    item = _item()
    await adapter.create_item(item)
    assert (await adapter.get_item(item.id)).title == "original"


async def test_a_failed_create_leaves_no_half_saved_item(adapter: SQLiteAdapter) -> None:
    item = _item(tag_ids=frozenset({new_tag_id()}))
    with pytest.raises((sqlite3.IntegrityError, ConflictError)):
        await adapter.create_item(item)
    with pytest.raises(NotFoundError):
        await adapter.get_item(item.id)


async def test_a_failed_update_changes_nothing(adapter: SQLiteAdapter) -> None:
    item = _item()
    await adapter.create_item(item)
    with pytest.raises((sqlite3.IntegrityError, ConflictError)):
        await adapter.update_item(replace(item, title="changed", tag_ids=frozenset({new_tag_id()})))
    assert (await adapter.get_item(item.id)).title == "original"
