"""Tests for blob JSON serde + the in-memory fake store."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.blob._serde import dump_document, load_document
from notesmcp.adapters.blob._store import _BlobStore
from notesmcp.adapters.blob.cache import _Cache
from notesmcp.core.errors import AdapterError
from tests.adapters.blob.fake_store import FakeBlobStore

pytestmark = pytest.mark.asyncio


async def _open(tmp_path: Path, name: str = "blob.db") -> _Cache:
    c = _Cache(path=tmp_path / name)
    await c.open()
    await c.migrate()
    return c


def _item_row(item_id: str, **over: object) -> dict:
    base: dict = dict(
        id=item_id,
        title="t",
        body="",
        is_task=1,
        done=0,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        created_at="2026-05-20T00:00:00+00:00",
        updated_at="2026-05-20T00:00:00+00:00",
        archived=0,
    )
    base.update(over)
    return base


async def test_fake_store_roundtrip() -> None:
    store = FakeBlobStore()
    assert isinstance(store, _BlobStore)
    assert await store.download() is None
    await store.upload(b"hello")
    assert await store.download() == b"hello"
    assert store.upload_count == 1


async def test_dump_then_load_roundtrip(tmp_path: Path) -> None:
    src = await _open(tmp_path, "src.db")
    try:
        await src.create_project(
            {
                "id": "p1",
                "name": "Work",
                "parent_id": None,
                "archived": 0,
                "created_at": "2026-05-20T00:00:00+00:00",
                "updated_at": "2026-05-20T00:00:00+00:00",
            }
        )
        await src.create_item(_item_row("i1", title="hello", project_id="p1"))
        tag = await src.get_or_create_tag_row("bug")
        await src.set_item_tag_ids("i1", {tag["id"]})
        data = await dump_document(src)
    finally:
        await src.close()
    dst = await _open(tmp_path, "dst.db")
    try:
        await load_document(dst, data)
        rows = await dst.find_item_rows(include_archived=True)
        assert len(rows) == 1
        assert rows[0]["title"] == "hello"
        assert await dst.get_item_tag_ids("i1") == {tag["id"]}
        projects = await dst.list_project_rows()
        assert len(projects) == 1
    finally:
        await dst.close()


async def test_load_rejects_bad_version(tmp_path: Path) -> None:
    dst = await _open(tmp_path)
    try:
        with pytest.raises(AdapterError, match="version"):
            await load_document(dst, b'{"version": 999, "items": []}')
    finally:
        await dst.close()


async def test_load_rejects_corrupt_json(tmp_path: Path) -> None:
    dst = await _open(tmp_path)
    try:
        with pytest.raises(AdapterError, match="corrupt"):
            await load_document(dst, b"not json{{{")
    finally:
        await dst.close()


async def test_load_replaces_existing_contents(tmp_path: Path) -> None:
    dst = await _open(tmp_path)
    try:
        await dst.create_item(_item_row("old"))
        empty = b'{"version": 1, "items": [], "projects": [], "tags": [], "dependencies": []}'
        await load_document(dst, empty)
        assert await dst.find_item_rows(include_archived=True) == []
    finally:
        await dst.close()
