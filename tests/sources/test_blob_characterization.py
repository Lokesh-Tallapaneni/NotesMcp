"""Behaviour the legacy BlobAdapter tests asserted, checked on BlobSource + UnifiedCache."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ReadOnlyError
from notesmcp.core.ids import ItemId
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.blob.source import BlobSource, DropboxSource, GDriveSource, S3Source
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_blob_source import FakeBlobStore, _item_row, _payload

_DROPBOX = {
    "app_key": "k",
    "app_secret": "s",
    "refresh_token": "sl.test-token",
    "path": "/notes/data.json",
}
_S3 = {
    "bucket": "mybucket",
    "key": "notes/data.json",
    "region": "us-east-1",
    "access_key_id": "AKIAIOSFODNN7EXAMPLE",
    "secret_access_key": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
}
_FILE_ID = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms"
_GDRIVE = {
    "client_id": "c",
    "client_secret": "s",
    "refresh_token": "ya29.test-token",
    "file_id": _FILE_ID,
}

_STORES = [
    pytest.param(DropboxSource, "dropbox", _DROPBOX, {"path": "/notes/data.json"}, id="dropbox"),
    pytest.param(
        S3Source,
        "s3",
        _S3,
        {"bucket": "mybucket", "key": "notes/data.json", "region": "us-east-1"},
        id="s3",
    ),
    pytest.param(GDriveSource, "gdrive", _GDRIVE, {"file_id": _FILE_ID}, id="gdrive"),
]


@pytest.fixture
async def cache(tmp_path: Any) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.parametrize(("cls", "name", "creds", "identity"), _STORES)
async def test_backend_info_names_the_store_and_where_the_file_is(
    cache: UnifiedCache,
    cls: Any,
    name: str,
    creds: dict[str, str | None],
    identity: dict[str, str],
) -> None:
    source = await cls.from_context(source_context(cache, name, creds=creds))
    info = await source.backend_info()
    assert info["backend"] == name
    assert info["is_remote"] is True
    assert info["identity"]["store"] == name
    assert {k: info["identity"][k] for k in identity} == identity


@pytest.mark.parametrize(("cls", "name", "creds", "identity"), _STORES)
async def test_backend_info_never_shows_a_secret(
    cache: UnifiedCache,
    cls: Any,
    name: str,
    creds: dict[str, str | None],
    identity: dict[str, str],
) -> None:
    source = await cls.from_context(source_context(cache, name, creds=creds))
    info = await source.backend_info()
    flat = " ".join(str(v) for v in info["identity"].values())
    for secret in ("sl.", "ya29", "AKIA", "wJalr", "Bearer"):
        assert secret not in flat


async def test_synced_items_carry_the_store_name_as_their_source(cache: UnifiedCache) -> None:
    store = FakeBlobStore(_payload([_item_row(id="A")]))
    await BlobSource(source_context(cache, "dropbox"), store).sync(since=None, identity=None)
    assert len(await cache.find_item_rows(source="dropbox", include_archived=True)) == 1
    assert await cache.find_item_rows(source="blob", include_archived=True) == []


async def test_sync_keeps_every_timestamp_of_an_item(cache: UnifiedCache) -> None:
    row = {
        **_item_row(id="A", done=1),
        "done_at": "2026-06-03T08:30:00+00:00",
        "due_at": "2026-06-01T09:00:00+00:00",
        "snoozed_until": "2026-06-05T07:00:00+00:00",
    }
    await BlobSource(source_context(cache, "dropbox"), FakeBlobStore(_payload([row]))).sync(
        since=None, identity=None
    )
    cached = await cache.get_item_by_external(source="dropbox", external_id="A")
    assert cached is not None
    stamps = {k: str(cached[k])[:16] for k in ("done_at", "due_at", "snoozed_until")}
    assert stamps == {
        "done_at": "2026-06-03T08:30",
        "due_at": "2026-06-01T09:00",
        "snoozed_until": "2026-06-05T07:00",
    }


async def test_an_archived_item_in_the_file_is_cached_archived(cache: UnifiedCache) -> None:
    store = FakeBlobStore(_payload([_item_row(id="A", archived=1), _item_row(id="B")]))
    await BlobSource(source_context(cache, "dropbox"), store).sync(since=None, identity=None)
    visible = {str(r["external_id"]) for r in await cache.find_item_rows(source="dropbox")}
    everything = await cache.find_item_rows(source="dropbox", include_archived=True)
    assert visible == {"B"}
    assert {str(r["external_id"]) for r in everything} == {"A", "B"}


async def test_synced_items_are_found_by_search(cache: UnifiedCache) -> None:
    store = FakeBlobStore(
        _payload([_item_row(id="A", title="alpha unique keyword"), _item_row(id="B", title="beta")])
    )
    await BlobSource(source_context(cache, "dropbox"), store).sync(since=None, identity=None)
    hits = await cache.search_item_rows("unique")
    assert [str(r["external_id"]) for r in hits] == ["A"]


async def test_sync_never_uploads_to_the_store(cache: UnifiedCache) -> None:
    class _NoUpload(FakeBlobStore):
        uploads = 0

        async def upload(self, data: bytes) -> None:
            self.uploads += 1

    store = _NoUpload(_payload([_item_row(id="A")]))
    await BlobSource(source_context(cache, "dropbox"), store).sync(since=None, identity=None)
    assert store.uploads == 0


@pytest.mark.parametrize(
    ("verb", "args"),
    [
        ("mark_done", ()),
        ("set_body", ("new body",)),
        ("set_due", (datetime(2026, 7, 1, tzinfo=UTC),)),
    ],
)
async def test_writes_to_a_blob_item_are_refused_as_read_only(
    cache: UnifiedCache, verb: str, args: tuple[Any, ...]
) -> None:
    source = BlobSource(
        source_context(cache, "dropbox"), FakeBlobStore(_payload([_item_row(id="A")]))
    )
    await source.sync(since=None, identity=None)
    svc = AggregatorService(
        cache=cache,
        sources={"dropbox": source},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    row = await cache.get_item_by_external(source="dropbox", external_id="A")
    assert row is not None
    with pytest.raises(ReadOnlyError):
        await getattr(svc, verb)(ItemId(str(row["id"])), *args)
