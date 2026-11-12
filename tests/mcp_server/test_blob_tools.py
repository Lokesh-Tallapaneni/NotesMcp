"""Tool-level tests for blob_sync and blob_sync_status."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from notesmcp.adapters.blob.base import BlobAdapter
from notesmcp.core.errors import AdapterError
from notesmcp.core.services import ItemService
from notesmcp.web.routes.backends import HANDLERS
from tests.adapters.blob.fake_store import FakeBlobStore
from tests.core.fake_adapter import FakeAdapter

blob_sync, blob_sync_status = HANDLERS["blob"]

pytestmark = pytest.mark.asyncio


def _clock() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def blob_svc(tmp_path: Path) -> AsyncIterator[ItemService]:
    """ItemService wired to a real BlobAdapter backed by an in-memory FakeBlobStore."""
    adapter = BlobAdapter(store=FakeBlobStore(), cache_path=tmp_path / "blob.db")
    await adapter.open()
    try:
        yield ItemService(adapter=adapter, clock=_clock)
    finally:
        await adapter.close()


@pytest_asyncio.fixture
async def fake_svc() -> ItemService:
    """ItemService wired to a non-blob adapter (FakeAdapter)."""
    return ItemService(adapter=FakeAdapter(), clock=_clock)


async def test_blob_sync_dispatches(blob_svc: ItemService) -> None:
    result = (await blob_sync(blob_svc)).model_dump()
    assert result["ok"] is True
    assert isinstance(result["duration_ms"], int)


async def test_blob_sync_status_snapshot(blob_svc: ItemService) -> None:
    status = (await blob_sync_status(blob_svc)).model_dump()
    assert status["backend"] == "fake"
    assert status["items_cached"] == 0
    assert "last_sync_at" in status


async def test_blob_sync_rejects_non_blob_backend(fake_svc: ItemService) -> None:
    with pytest.raises(AdapterError) as ei:
        await blob_sync(fake_svc)
    assert ei.value.backend == "blob"


async def test_blob_sync_status_rejects_non_blob_backend(fake_svc: ItemService) -> None:
    with pytest.raises(AdapterError) as ei:
        await blob_sync_status(fake_svc)
    assert ei.value.backend == "blob"
