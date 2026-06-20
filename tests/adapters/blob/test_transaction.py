"""BlobAdapter.transaction() batches mutations into one remote upload."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from notesmcp.adapters.blob._store import _FakeBlobStore
from notesmcp.adapters.blob.base import BlobAdapter
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, Project

pytestmark = pytest.mark.asyncio


def _item(item_id: str, *, title: str = "t") -> Item:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    return Item(
        id=ItemId(item_id),
        title=title,
        body="",
        is_task=True,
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


def _project(project_id: str, *, name: str = "p") -> Project:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    return Project(
        id=ProjectId(project_id),
        name=name,
        parent_id=None,
        archived=False,
        created_at=now,
        updated_at=now,
    )


async def test_transaction_batches_mutations_into_one_upload(
    adapter: BlobAdapter, store: _FakeBlobStore
) -> None:
    store.upload_count = 0
    async with adapter.transaction():
        await adapter.create_project(_project("p1"))
        await adapter.create_item(_item("i1"))
        await adapter.create_item(_item("i2"))
        await adapter.create_item(_item("i3"))
    assert store.upload_count == 1


async def test_transaction_error_skips_upload(adapter: BlobAdapter, store: _FakeBlobStore) -> None:
    store.upload_count = 0
    with pytest.raises(RuntimeError):
        async with adapter.transaction():
            await adapter.create_item(_item("i1"))
            raise RuntimeError("boom")
    assert store.upload_count == 0


async def test_non_transactional_path_still_flushes_per_mutation(
    adapter: BlobAdapter, store: _FakeBlobStore
) -> None:
    store.upload_count = 0
    await adapter.create_item(_item("i1"))
    await adapter.create_item(_item("i2"))
    assert store.upload_count == 2


async def test_nested_transactions_collapse_to_outer_commit(
    adapter: BlobAdapter, store: _FakeBlobStore
) -> None:
    store.upload_count = 0
    async with adapter.transaction():
        await adapter.create_item(_item("i1"))
        async with adapter.transaction():
            await adapter.create_item(_item("i2"))
            await adapter.create_item(_item("i3"))
        # Inner exit must not flush while still inside the outer transaction.
        assert store.upload_count == 0
    assert store.upload_count == 1


async def test_transaction_persists_all_mutations(tmp_path: Path, store: _FakeBlobStore) -> None:
    primary = BlobAdapter(store=store, cache_path=tmp_path / "primary.db")
    await primary.open()
    try:
        async with primary.transaction():
            await primary.create_item(_item("i1", title="one"))
            await primary.create_item(_item("i2", title="two"))
    finally:
        await primary.close()

    # Fresh cache against the same store: data must come from the uploaded blob.
    fresh = BlobAdapter(store=store, cache_path=tmp_path / "fresh.db")
    await fresh.open()
    try:
        status = await fresh.sync_status()
        assert status["items_cached"] == 2
    finally:
        await fresh.close()
