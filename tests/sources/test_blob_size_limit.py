"""A blob document over the size limit is refused before it is parsed or stored (P18 / BL-4)."""

from __future__ import annotations

import json

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core import limits
from notesmcp.sources.blob.source import BlobSource
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_blob_source import FakeBlobStore, _item_row, _payload


def _oversized_valid_document() -> bytes:
    """A document the parser would accept, padded with whitespace past the limit."""
    body = json.dumps(_payload([_item_row(id="BIG")])).encode("utf-8")
    return body + b" " * (limits.MAX_BLOB_BYTES + 1 - len(body))


class _RawStore(FakeBlobStore):
    """A store whose file is a fixed byte string."""

    def __init__(self, raw: bytes) -> None:
        super().__init__(None)
        self._raw = raw

    async def download(self) -> bytes | None:
        return self._raw


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_an_oversized_document_fails_the_sync_with_a_readable_reason(
    cache: UnifiedCache,
) -> None:
    source = BlobSource(source_context(cache, "dropbox"), _RawStore(_oversized_valid_document()))
    result = await source.sync(since=None, identity=None)
    assert result.outcome == "failed"
    assert result.error is not None and "small-vault" in result.error
    assert "MiB" in result.error


async def test_an_oversized_document_changes_nothing(cache: UnifiedCache) -> None:
    await BlobSource(
        source_context(cache, "dropbox"), FakeBlobStore(_payload([_item_row(id="A")]))
    ).sync(since=None, identity=None)
    before = await cache.count_items(source="dropbox")
    result = await BlobSource(
        source_context(cache, "dropbox"), _RawStore(_oversized_valid_document())
    ).sync(since=None, identity=None)
    assert result.outcome == "failed"
    assert await cache.count_items(source="dropbox") == before == 1


async def test_a_document_at_the_limit_is_still_read(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FakeBlobStore(_payload([_item_row(id="A")]))
    size = len(await store.download() or b"")
    monkeypatch.setattr("notesmcp.sources.blob.source.MAX_BLOB_BYTES", size)
    result = await BlobSource(source_context(cache, "dropbox"), store).sync(
        since=None, identity=None
    )
    assert result.outcome == "ok"


async def test_the_health_check_reports_an_oversized_document_as_unhealthy(
    cache: UnifiedCache,
) -> None:
    source = BlobSource(source_context(cache, "dropbox"), _RawStore(_oversized_valid_document()))
    health = await source.health_check()
    assert health.healthy is False
    assert health.exc_class == "AdapterError"
