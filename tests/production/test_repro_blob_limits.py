"""Reproduction for production-deployment-plan P18: blob sources hold the whole vault in memory."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from notesmcp.adapters.blob._store import _FakeBlobStore
from notesmcp.adapters.blob.base import MAX_BLOB_BYTES, BlobAdapter
from notesmcp.core.errors import AdapterError
from notesmcp.core.ids import ItemId
from notesmcp.core.models import Item


def _item() -> Item:
    now = datetime.now(UTC)
    return Item(
        id=ItemId("01ARZ3NDEKTSV4RRFFQ69G5FAV"),
        title="this document is now too large to upload",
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


async def test_p18_oversized_remote_document_fails_fast_with_a_readable_error(
    tmp_path: Path,
) -> None:
    store = _FakeBlobStore()
    store._data = b"x" * (MAX_BLOB_BYTES + 1)
    adapter = BlobAdapter(store=store, cache_path=tmp_path / "blob.db")
    with pytest.raises(AdapterError, match="small-vault"):
        await adapter.open()
    await adapter._cache.close()


async def test_p18_writes_that_would_exceed_the_limit_are_refused_before_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _FakeBlobStore()
    adapter = BlobAdapter(store=store, cache_path=tmp_path / "blob.db")
    await adapter.open()
    try:
        monkeypatch.setattr("notesmcp.adapters.blob.base.MAX_BLOB_BYTES", 10)
        before = store.upload_count
        with pytest.raises(AdapterError, match="small-vault"):
            await adapter.create_item(_item())
        assert store.upload_count == before
    finally:
        await adapter.close()
