"""Tests for BlobSource — pulls a JSON dataset from a Dropbox/S3/GDrive store
and upserts items into UnifiedCache. Identity is unused (blob is single-user)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from notesmcp.adapters.blob.store import BlobStat
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.core.limits import MAX_BLOB_BYTES
from notesmcp.providers.contract import SyncResult
from notesmcp.sources.blob.source import BlobSource
from tests.databases import make_cache
from tests.providers._context import source_context


class FakeBlobStore:
    """In-memory BlobStore that returns a fixed JSON payload; a subclass changes the file by
    overriding ``_bytes``, which both ``stat`` and ``download`` read."""

    name = "fake"

    def __init__(
        self,
        payload: dict[str, Any] | None,
        *,
        raise_on_download: Exception | None = None,
    ) -> None:
        self._payload = payload
        self.identity: dict[str, str] = {"file": "test.json"}
        self._raise = raise_on_download
        self.opened = 0
        self.closed = 0
        self.downloads = 0

    async def open(self) -> None:
        self.opened += 1

    async def close(self) -> None:
        self.closed += 1

    def _bytes(self) -> bytes | None:
        if self._raise is not None:
            raise self._raise
        if self._payload is None:
            return None
        return json.dumps(self._payload, sort_keys=True).encode("utf-8")

    async def download(self) -> bytes | None:
        self.downloads += 1
        return self._bytes()

    async def stat(self) -> BlobStat | None:
        data = self._bytes()
        if data is None:
            return None
        return BlobStat(size=len(data), revision=hashlib.sha256(data).hexdigest())

    async def upload(self, data: bytes) -> None:
        raise NotImplementedError

    def describe(self) -> str:
        return "fake-store"


def _payload(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": 1,
        "items": items,
        "projects": [],
        "tags": [],
        "dependencies": [],
    }


def _item_row(
    *,
    id: str,
    title: str = "t",
    body: str = "",
    is_task: int = 1,
    done: int = 0,
    archived: int = 0,
    created_at: str = "2026-06-01T00:00:00+00:00",
    updated_at: str = "2026-06-02T00:00:00+00:00",
) -> dict[str, Any]:
    return {
        "id": id,
        "title": title,
        "body": body,
        "is_task": is_task,
        "done": done,
        "done_at": None,
        "due_at": None,
        "snoozed_until": None,
        "project_id": None,
        "created_at": created_at,
        "updated_at": updated_at,
        "archived": archived,
        "tag_ids": [],
    }


@pytest.fixture
async def cache(tmp_path) -> UnifiedCache:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_blob_sync_upserts_items_with_assigned_to_me_zero(
    cache: UnifiedCache,
) -> None:
    payload = _payload(
        [
            _item_row(id="01ULID0001", title="Hello", body="World", is_task=1, done=0),
            _item_row(id="01ULID0002", title="Second", body="", is_task=0, done=0),
        ]
    )
    store = FakeBlobStore(payload)
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    result = await src.sync(since=None, identity=None)
    assert isinstance(result, SyncResult)
    assert result.outcome == "ok"
    assert result.items_upserted == 2
    rows = await cache.find_item_rows(source="dropbox", include_archived=True)
    assert len(rows) == 2
    assert all(r["assigned_to_me"] == 0 for r in rows)
    by_eid = {r["external_id"]: r for r in rows}
    assert by_eid["01ULID0001"]["title"] == "Hello"
    assert by_eid["01ULID0001"]["body"] == "World"
    assert by_eid["01ULID0001"]["is_task"] == 1
    assert by_eid["01ULID0002"]["is_task"] == 0


@pytest.mark.asyncio
async def test_blob_sync_empty_blob_is_noop(cache: UnifiedCache) -> None:
    store = FakeBlobStore(_payload([]))
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok"
    assert result.items_upserted == 0
    rows = await cache.find_item_rows(source="dropbox", include_archived=True)
    assert rows == []


@pytest.mark.asyncio
async def test_blob_sync_missing_blob_returns_ok_zero(cache: UnifiedCache) -> None:
    # download() -> None means the blob hasn't been created yet.
    store = FakeBlobStore(None)
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok"
    assert result.items_upserted == 0


@pytest.mark.asyncio
async def test_blob_sync_corrupt_blob_fails_cleanly(cache: UnifiedCache) -> None:
    class _Corrupt(FakeBlobStore):
        def _bytes(self) -> bytes | None:
            return b"not-json{"

    store = _Corrupt(None)
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    result = await src.sync(since=None, identity=None)
    assert result.outcome == "failed"
    assert result.error is not None


@pytest.mark.asyncio
async def test_blob_sync_unsupported_version_fails(cache: UnifiedCache) -> None:
    bad = {"version": 999, "items": [], "projects": [], "tags": []}
    store = FakeBlobStore(bad)
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    result = await src.sync(since=None, identity=None)
    assert result.outcome == "failed"
    assert result.error is not None


@pytest.mark.asyncio
async def test_blob_backend_info_marks_remote(cache: UnifiedCache) -> None:
    store = FakeBlobStore(_payload([]))
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    info = await src.backend_info()
    assert info["backend"] == "dropbox"
    assert info["is_remote"] is True
    assert isinstance(info["identity"], dict)


@pytest.mark.asyncio
async def test_blob_health_check_green_on_download_ok(cache: UnifiedCache) -> None:
    store = FakeBlobStore(_payload([]))
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    hc = await src.health_check()
    assert hc.healthy is True
    assert hc.exc_class is None


@pytest.mark.asyncio
async def test_blob_health_check_red_on_a_store_error(cache: UnifiedCache) -> None:
    store = FakeBlobStore(None, raise_on_download=AdapterError(backend="fake", message="down"))
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    hc = await src.health_check()
    assert hc.healthy is False
    assert hc.exc_class == "AdapterError"


@pytest.mark.asyncio
async def test_blob_health_check_lets_a_programming_error_through(cache: UnifiedCache) -> None:
    store = FakeBlobStore(None, raise_on_download=RuntimeError("boom"))
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    with pytest.raises(RuntimeError):
        await src.health_check()


@pytest.mark.asyncio
async def test_blob_sync_reuses_existing_id_on_re_sync(cache: UnifiedCache) -> None:
    payload = _payload([_item_row(id="01EXT0001", title="v1")])
    store = FakeBlobStore(payload)
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    await src.sync(since=None, identity=None)
    rows1 = await cache.find_item_rows(source="dropbox", include_archived=True)
    assert len(rows1) == 1
    first_id = rows1[0]["id"]

    # Second sync with same external_id but updated title.
    store2 = FakeBlobStore(_payload([_item_row(id="01EXT0001", title="v2")]))
    src2 = BlobSource(source_context(cache, "dropbox", Settings()), store2)
    await src2.sync(since=None, identity=None)
    rows2 = await cache.find_item_rows(source="dropbox", include_archived=True)
    assert len(rows2) == 1
    assert rows2[0]["id"] == first_id
    assert rows2[0]["title"] == "v2"


async def _blob_ids(cache: UnifiedCache) -> set[str]:
    rows = await cache.find_item_rows(source="dropbox", include_archived=True)
    return {str(r["external_id"]) for r in rows}


@pytest.mark.asyncio
async def test_blob_sync_removes_items_deleted_from_the_file(cache: UnifiedCache) -> None:
    both = FakeBlobStore(_payload([_item_row(id="A"), _item_row(id="B")]))
    await BlobSource(source_context(cache, "dropbox", Settings()), both).sync(
        since=None, identity=None
    )
    one = FakeBlobStore(_payload([_item_row(id="B")]))
    result = await BlobSource(source_context(cache, "dropbox", Settings()), one).sync(
        since=None, identity=None
    )
    assert result.items_deleted == 1
    assert await _blob_ids(cache) == {"B"}


@pytest.mark.asyncio
async def test_blob_sync_of_an_empty_file_removes_everything_it_held(cache: UnifiedCache) -> None:
    full = FakeBlobStore(_payload([_item_row(id="A")]))
    await BlobSource(source_context(cache, "dropbox", Settings()), full).sync(
        since=None, identity=None
    )
    empty = FakeBlobStore(_payload([]))
    await BlobSource(source_context(cache, "dropbox", Settings()), empty).sync(
        since=None, identity=None
    )
    assert await _blob_ids(cache) == set()


@pytest.mark.asyncio
async def test_blob_sync_keeps_items_when_the_file_is_missing(cache: UnifiedCache) -> None:
    full = FakeBlobStore(_payload([_item_row(id="A")]))
    await BlobSource(source_context(cache, "dropbox", Settings()), full).sync(
        since=None, identity=None
    )
    absent = FakeBlobStore(None)
    result = await BlobSource(source_context(cache, "dropbox", Settings()), absent).sync(
        since=None, identity=None
    )
    assert result.items_deleted == 0
    assert await _blob_ids(cache) == {"A"}


@pytest.mark.asyncio
async def test_blob_sync_keeps_items_when_the_download_fails(cache: UnifiedCache) -> None:
    from notesmcp.core.errors import AdapterError

    full = FakeBlobStore(_payload([_item_row(id="A")]))
    await BlobSource(source_context(cache, "dropbox", Settings()), full).sync(
        since=None, identity=None
    )
    broken = FakeBlobStore(None, raise_on_download=AdapterError(backend="fake", message="down"))
    result = await BlobSource(source_context(cache, "dropbox", Settings()), broken).sync(
        since=None, identity=None
    )
    assert result.outcome == "failed"
    assert await _blob_ids(cache) == {"A"}


@pytest.mark.asyncio
async def test_blob_sync_never_touches_another_sources_items(cache: UnifiedCache) -> None:
    await cache.upsert_item(
        id="01LOCAL0000000000000000001", source="local", external_id=None, title="mine"
    )
    empty = FakeBlobStore(_payload([]))
    await BlobSource(source_context(cache, "dropbox", Settings()), empty).sync(
        since=None, identity=None
    )
    rows = await cache.find_item_rows(source="local", include_archived=True)
    assert len(rows) == 1


@pytest.mark.parametrize(
    "bad",
    [
        "not-an-object",
        {"title": "no id"},
        {"id": "", "title": "blank id"},
        {"id": "01ULIDBAD", "due_at": "not-a-date"},
        {"id": "01ULIDBAD", "done": "yes"},
    ],
)
async def test_blob_sync_with_a_malformed_item_fails_before_writing_anything(
    cache: UnifiedCache, bad: Any
) -> None:
    store = FakeBlobStore(_payload([_item_row(id="01ULIDGOOD"), bad]))
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    result = await src.sync(since=None, identity=None)
    assert result.outcome == "failed"
    assert "item" in (src._last_error or "")
    assert await cache.find_item_rows(source="dropbox", include_archived=True) == []


async def test_blob_sync_whose_items_field_is_not_a_list_fails(cache: UnifiedCache) -> None:
    store = FakeBlobStore({"version": 1, "items": {"id": "x"}})
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    result = await src.sync(since=None, identity=None)
    assert result.outcome == "failed"


def _full_document() -> dict[str, Any]:
    stamp = "2026-06-01T00:00:00+00:00"
    blocker = {**_item_row(id="I1", title="Blocker"), "project_id": "P2", "tag_ids": ["T1"]}
    blocked = {**_item_row(id="I2", title="Blocked"), "tag_ids": ["T1", "T2"]}
    return {
        "version": 1,
        "items": [blocker, blocked],
        "projects": [
            {
                "id": "P1",
                "name": "Work",
                "parent_id": None,
                "archived": 0,
                "created_at": stamp,
                "updated_at": stamp,
            },
            {
                "id": "P2",
                "name": "API",
                "parent_id": "P1",
                "archived": 0,
                "created_at": stamp,
                "updated_at": stamp,
            },
        ],
        "tags": [{"id": "T1", "name": "urgent"}, {"id": "T2", "name": "home"}],
        "dependencies": [{"blocker_id": "I1", "blocked_id": "I2"}],
    }


async def test_blob_sync_keeps_the_files_projects_tags_and_dependencies(
    cache: UnifiedCache,
) -> None:
    src = BlobSource(source_context(cache, "dropbox", Settings()), FakeBlobStore(_full_document()))
    assert (await src.sync(since=None, identity=None)).outcome == "ok"

    projects = {p["external_id"]: p for p in await cache.list_project_rows(source="dropbox")}
    assert projects["P1"]["name"] == "Work"
    assert projects["P2"]["parent_id"] == projects["P1"]["id"]
    rows = {r["external_id"]: r for r in await cache.find_item_rows(source="dropbox")}
    assert rows["I1"]["project_id"] == projects["P2"]["id"]
    assert rows["I2"]["project_id"] is None
    names = await cache.get_tag_names_for_items([rows["I1"]["id"], rows["I2"]["id"]])
    assert names == {rows["I1"]["id"]: ["urgent"], rows["I2"]["id"]: ["home", "urgent"]}
    assert await cache.list_blockers(item_id=rows["I2"]["id"]) == [rows["I1"]["id"]]


async def test_blob_resync_follows_the_file_for_tags_and_dependencies(
    cache: UnifiedCache,
) -> None:
    doc = _full_document()
    store = FakeBlobStore(doc)
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    await src.sync(since=None, identity=None)
    doc["items"][1]["tag_ids"] = []
    doc["dependencies"] = []
    await src.sync(since=None, identity=None)

    rows = {r["external_id"]: r for r in await cache.find_item_rows(source="dropbox")}
    assert await cache.get_tag_names_for_items([rows["I2"]["id"]]) == {}
    assert await cache.list_blockers(item_id=rows["I2"]["id"]) == []
    project_ids = {p["id"] for p in await cache.list_project_rows(source="dropbox")}
    assert rows["I1"]["project_id"] in project_ids


@pytest.mark.parametrize(
    ("where", "change"),
    [
        ("item project", lambda d: d["items"][0].update(project_id="P-missing")),
        ("item tag", lambda d: d["items"][0].update(tag_ids=["T-missing"])),
        ("project parent", lambda d: d["projects"][1].update(parent_id="P-missing")),
        ("project cycle", lambda d: d["projects"][0].update(parent_id="P2")),
        ("dependency", lambda d: d["dependencies"].append({"blocker_id": "X", "blocked_id": "I2"})),
        ("tag name", lambda d: d["tags"][0].update(name="")),
    ],
)
async def test_blob_sync_with_a_dangling_reference_fails_before_writing_anything(
    cache: UnifiedCache, where: str, change: Any
) -> None:
    doc = _full_document()
    change(doc)
    src = BlobSource(source_context(cache, "dropbox", Settings()), FakeBlobStore(doc))
    result = await src.sync(since=None, identity=None)
    assert result.outcome == "failed", where
    assert await cache.find_item_rows(source="dropbox", include_archived=True) == []
    assert await cache.list_project_rows(source="dropbox") == []


@pytest.mark.asyncio
async def test_blob_sync_of_an_unchanged_file_does_not_download_it_again(
    cache: UnifiedCache,
) -> None:
    store = FakeBlobStore(_payload([_item_row(id="01ULID0001", title="Hello")]))
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    await src.sync(since=None, identity=None)
    again = await src.sync(since=None, identity=None)
    assert store.downloads == 1 and again.outcome == "ok" and again.items_upserted == 0
    store._payload = _payload([_item_row(id="01ULID0001", title="Hello again")])
    await src.sync(since=None, identity=None)
    assert store.downloads == 2
    rows = await cache.find_item_rows(source="dropbox", include_archived=True)
    assert [r["title"] for r in rows] == ["Hello again"]


class _HugeBlobStore(FakeBlobStore):
    async def stat(self) -> BlobStat | None:
        return BlobStat(size=MAX_BLOB_BYTES + 1, revision="r1")


@pytest.mark.asyncio
async def test_blob_sync_refuses_a_file_over_the_limit_before_downloading_it(
    cache: UnifiedCache,
) -> None:
    store = _HugeBlobStore(_payload([]))
    src = BlobSource(source_context(cache, "dropbox", Settings()), store)
    result = await src.sync(since=None, identity=None)
    assert result.outcome != "ok" and "over the" in (result.error or "")
    assert store.downloads == 0
