"""BlobAdapter conformance against the shared StorageAdapter contract."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio

from notesmcp.adapters.blob._store import _FakeBlobStore
from notesmcp.adapters.blob.base import BlobAdapter
from tests.adapters._conformance import ConformanceTests


class TestBlobConformance(ConformanceTests):
    @pytest_asyncio.fixture
    async def adapter(self, tmp_path: Path) -> AsyncIterator[BlobAdapter]:
        ad = BlobAdapter(
            store=_FakeBlobStore(), cache_path=tmp_path / "blob.db"
        )
        await ad.open()
        try:
            yield ad
        finally:
            await ad.close()
