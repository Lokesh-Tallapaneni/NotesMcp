"""Tool-level tests for blob_sync and blob_sync_status."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from notesmcp.adapters.blob._store import _FakeBlobStore
from notesmcp.adapters.blob.base import BlobAdapter
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import ToolError, Tools, build_tools
from tests.core.fake_adapter import FakeAdapter

pytestmark = pytest.mark.asyncio


def _clock() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def blob_tools(tmp_path: Path) -> AsyncIterator[Tools]:
    """Tools wired to a real BlobAdapter backed by an in-memory _FakeBlobStore."""
    adapter = BlobAdapter(store=_FakeBlobStore(), cache_path=tmp_path / "blob.db")
    await adapter.open()
    try:
        yield build_tools(ItemService(adapter=adapter, clock=_clock))
    finally:
        await adapter.close()


@pytest_asyncio.fixture
async def fake_tools() -> Tools:
    """Tools wired to a non-blob adapter (FakeAdapter)."""
    return build_tools(ItemService(adapter=FakeAdapter(), clock=_clock))


async def test_blob_sync_dispatches(blob_tools: Tools) -> None:
    result = await blob_tools.blob_sync()
    assert result["ok"] is True
    assert isinstance(result["duration_ms"], int)


async def test_blob_sync_status_snapshot(blob_tools: Tools) -> None:
    status = await blob_tools.blob_sync_status()
    assert status["backend"] == "fake"
    assert status["items_cached"] == 0
    assert "last_sync_at" in status


async def test_blob_sync_rejects_non_blob_backend(fake_tools: Tools) -> None:
    with pytest.raises(ToolError) as ei:
        await fake_tools.blob_sync()
    assert ei.value.code == "adapter_error"
    assert "blob" in str(ei.value).lower()


async def test_blob_sync_status_rejects_non_blob_backend(fake_tools: Tools) -> None:
    with pytest.raises(ToolError) as ei:
        await fake_tools.blob_sync_status()
    assert ei.value.code == "adapter_error"
