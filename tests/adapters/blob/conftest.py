"""Shared fixtures for blob adapter tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio

from notesmcp.adapters.blob._store import _FakeBlobStore
from notesmcp.adapters.blob.base import BlobAdapter


@pytest_asyncio.fixture
async def store() -> _FakeBlobStore:
    return _FakeBlobStore()


@pytest_asyncio.fixture
async def adapter(
    tmp_path: Path, store: _FakeBlobStore
) -> AsyncIterator[BlobAdapter]:
    ad = BlobAdapter(store=store, cache_path=tmp_path / "blob.db")
    await ad.open()
    try:
        yield ad
    finally:
        await ad.close()
