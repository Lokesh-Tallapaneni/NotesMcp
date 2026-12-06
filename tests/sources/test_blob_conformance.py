"""BlobSource against the shared source contract (from tests/adapters/blob/test_conformance.py)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError
from notesmcp.providers.testing import SourceConformance
from notesmcp.sources.blob.source import BlobSource
from tests.providers._context import source_context
from tests.sources.test_blob_source import FakeBlobStore, _item_row, _payload


class _SwitchableStore(FakeBlobStore):
    """A store whose file and failure can be swapped between syncs."""

    def __init__(self) -> None:
        super().__init__(None)
        self.failure: Exception | None = None

    async def download(self) -> bytes | None:
        if self.failure is not None:
            raise self.failure
        return await super().download()


class TestBlobConformance(SourceConformance):
    source_name = "dropbox"
    expected_external_ids = frozenset({"01BLOB0001", "01BLOB0002"})

    def make_source(self, cache: UnifiedCache) -> BlobSource:
        self._store = _SwitchableStore()
        return BlobSource(source_context(cache, "dropbox"), self._store)

    @contextmanager
    def upstream(self) -> Iterator[None]:
        self._store.failure = None
        self._store._payload = _payload(
            [_item_row(id=i) for i in sorted(self.expected_external_ids)]
        )
        yield

    @contextmanager
    def failing_upstream(self) -> Iterator[None]:
        self._store.failure = AdapterError(backend="fake", message="server error")
        yield
