"""Item CRUD + read tests for BlobAdapter (write-through)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.adapters.blob._store import _FakeBlobStore
from notesmcp.adapters.blob.base import BlobAdapter
from notesmcp.core.errors import ConflictError, NotFoundError
from notesmcp.core.ids import ItemId, new_item_id
from notesmcp.core.models import Item, ItemQuery

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


def _item(**over: object) -> Item:
    base: dict[str, object] = dict(
        id=new_item_id(),
        title="t",
        body="",
        is_task=True,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
    )
    base.update(over)
    return Item(**base)  # type: ignore[arg-type]


async def test_create_item_caches_and_uploads(adapter: BlobAdapter, store: _FakeBlobStore) -> None:
    item = _item()
    await adapter.create_item(item)
    fetched = await adapter.get_item(item.id)
    assert fetched.id == item.id
    assert store.upload_count == 1


async def test_create_item_round_trips_fields(
    adapter: BlobAdapter,
) -> None:
    due = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    item = _item(title="hello", body="world", due_at=due)
    await adapter.create_item(item)
    fetched = await adapter.get_item(item.id)
    assert fetched.title == "hello"
    assert fetched.body == "world"
    assert fetched.due_at == due


async def test_blob_item_source_matches_store_name(adapter: BlobAdapter) -> None:
    """Round-tripping an Item through BlobAdapter attributes it to the store name."""
    item = _item()
    await adapter.create_item(item)
    fetched = await adapter.get_item(item.id)
    # _FakeBlobStore.name == "fake"; previously the hardcoded "blob" hid this
    assert fetched.source == "fake"


async def test_create_item_duplicate_raises_conflict(
    adapter: BlobAdapter, store: _FakeBlobStore
) -> None:
    item = _item()
    await adapter.create_item(item)
    with pytest.raises(ConflictError):
        await adapter.create_item(item)
    assert store.upload_count == 1


async def test_update_item_caches_and_uploads(adapter: BlobAdapter, store: _FakeBlobStore) -> None:
    item = _item(title="original")
    await adapter.create_item(item)
    updated = Item(
        id=item.id,
        title="changed",
        body=item.body,
        is_task=item.is_task,
        done=item.done,
        done_at=item.done_at,
        due_at=item.due_at,
        snoozed_until=item.snoozed_until,
        project_id=item.project_id,
        tag_ids=item.tag_ids,
        created_at=item.created_at,
        updated_at=_now(),
        archived=item.archived,
    )
    await adapter.update_item(updated)
    fetched = await adapter.get_item(item.id)
    assert fetched.title == "changed"
    assert store.upload_count == 2


async def test_update_item_missing_raises(adapter: BlobAdapter, store: _FakeBlobStore) -> None:
    item = _item()
    with pytest.raises(NotFoundError):
        await adapter.update_item(item)
    assert store.upload_count == 0


async def test_archive_item(adapter: BlobAdapter) -> None:
    item = _item()
    await adapter.create_item(item)
    await adapter.archive_item(item.id)
    results = await adapter.find_items(ItemQuery())
    assert all(r.id != item.id for r in results)
    results_inc = await adapter.find_items(ItemQuery(include_archived=True))
    assert any(r.id == item.id for r in results_inc)


async def test_archive_item_missing_raises(adapter: BlobAdapter, store: _FakeBlobStore) -> None:
    missing_id = ItemId(new_item_id())
    with pytest.raises(NotFoundError):
        await adapter.archive_item(missing_id)
    assert store.upload_count == 0


async def test_get_item_missing_raises(adapter: BlobAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_item(ItemId(new_item_id()))


async def test_find_items_is_task_filter(adapter: BlobAdapter) -> None:
    task = _item(title="task", is_task=True)
    note = _item(title="note", is_task=False)
    await adapter.create_item(task)
    await adapter.create_item(note)
    results = await adapter.find_items(ItemQuery(is_task=False))
    ids = {r.id for r in results}
    assert note.id in ids
    assert task.id not in ids


async def test_find_items_done_filter(adapter: BlobAdapter) -> None:
    done_item = _item(title="done", done=True)
    pending = _item(title="pending", done=False)
    await adapter.create_item(done_item)
    await adapter.create_item(pending)
    results = await adapter.find_items(ItemQuery(done=True))
    ids = {r.id for r in results}
    assert done_item.id in ids
    assert pending.id not in ids


async def test_search_returns_matches(adapter: BlobAdapter) -> None:
    alpha = _item(title="alpha unique keyword")
    beta = _item(title="beta something else")
    await adapter.create_item(alpha)
    await adapter.create_item(beta)
    results = await adapter.search("unique")
    ids = {r.id for r in results}
    assert alpha.id in ids
    assert beta.id not in ids
