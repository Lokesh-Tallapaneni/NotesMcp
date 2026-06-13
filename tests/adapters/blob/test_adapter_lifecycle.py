"""Lifecycle tests for BlobAdapter."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.blob._serde import dump_document
from notesmcp.adapters.blob._store import _FakeBlobStore
from notesmcp.adapters.blob.base import BlobAdapter
from notesmcp.adapters.blob.cache import _Cache
from notesmcp.core.ports import StorageAdapter

pytestmark = pytest.mark.asyncio


async def test_open_close_runs_migrations(adapter: BlobAdapter) -> None:
    assert await adapter.schema_versions() == [1]


async def test_satisfies_storage_protocol(adapter: BlobAdapter) -> None:
    assert isinstance(adapter, StorageAdapter)


async def test_open_with_empty_store_starts_blank(adapter: BlobAdapter) -> None:
    status = await adapter.sync_status()
    assert status["items_cached"] == 0
    assert status["backend"] == "blob"


async def test_sync_loads_from_store(tmp_path: Path) -> None:
    # Build a document in a standalone cache, put it in the store, then a
    # fresh adapter syncing from that store must see the data.
    seed = _Cache(path=tmp_path / "seed.db")
    await seed.open()
    await seed.migrate()
    await seed.create_item(
        {
            "id": "i1",
            "title": "from store",
            "body": "",
            "is_task": 1,
            "done": 0,
            "done_at": None,
            "due_at": None,
            "snoozed_until": None,
            "project_id": None,
            "created_at": "2026-05-20T00:00:00+00:00",
            "updated_at": "2026-05-20T00:00:00+00:00",
            "archived": 0,
        }
    )
    data = await dump_document(seed)
    await seed.close()

    store = _FakeBlobStore(initial=data)
    ad = BlobAdapter(store=store, cache_path=tmp_path / "blob.db")
    await ad.open()
    try:
        # open() already loaded; sync() reloads. Either way the item is present.
        status = await ad.sync_status()
        assert status["items_cached"] == 1
    finally:
        await ad.close()
