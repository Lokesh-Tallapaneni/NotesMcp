"""Idempotency key storage: kinds, expiry, purge, and the 0023 upgrade of old rows."""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.cache._types import IdempotencyRecord
from notesmcp.cache.unified import _MIGRATIONS_DIR, UnifiedCache
from notesmcp.core.errors import ConflictError
from tests.databases import make_cache

NOW = datetime(2026, 3, 1, tzinfo=UTC)
TTL = timedelta(days=30)


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _record(cache: UnifiedCache, kind: str, key: str, target: str, at: datetime) -> None:
    await cache.record_idempotency_key(
        kind=kind, key=key, target_id=target, request_hash="h", now=at, live_after=at - TTL
    )


async def _keys(cache: UnifiedCache) -> set[tuple[str, str]]:
    async with cache._require_conn().execute("SELECT kind, key FROM idempotency_keys") as cur:
        return {(str(r["kind"]), str(r["key"])) async for r in cur}


async def test_the_same_key_is_separate_per_kind(cache: UnifiedCache) -> None:
    await _record(cache, "item", "k", "item-1", NOW)
    await _record(cache, "project", "k", "proj-1", NOW)
    got = await cache.get_idempotency_record(kind="item", key="k", not_before=NOW - TTL)
    assert got == IdempotencyRecord(target_id="item-1", request_hash="h")
    got = await cache.get_idempotency_record(kind="project", key="k", not_before=NOW - TTL)
    assert got is not None and got.target_id == "proj-1"


async def test_a_record_older_than_the_cutoff_is_not_returned(cache: UnifiedCache) -> None:
    await _record(cache, "item", "k", "item-1", NOW)
    later = NOW + TTL + timedelta(seconds=1)
    assert await cache.get_idempotency_record(kind="item", key="k", not_before=later - TTL) is None


async def test_recording_leaves_expired_keys_to_the_purge_and_never_returns_them(
    cache: UnifiedCache,
) -> None:
    await _record(cache, "item", "old", "a", NOW)
    later = NOW + TTL + timedelta(days=1)
    await _record(cache, "project", "new", "c", later)
    assert await _keys(cache) == {("item", "old"), ("project", "new")}
    assert (
        await cache.get_idempotency_record(kind="item", key="old", not_before=later - TTL) is None
    )
    assert await cache.purge_idempotency_keys(before=later - TTL) == 1
    assert await _keys(cache) == {("project", "new")}


async def test_an_expired_key_can_be_recorded_again(cache: UnifiedCache) -> None:
    await _record(cache, "item", "k", "first", NOW)
    await cache._require_conn().execute(
        "UPDATE idempotency_keys SET created_at = ?", ((NOW - TTL * 2).isoformat(),)
    )
    await cache.record_idempotency_key(
        kind="item", key="k", target_id="second", request_hash="h2", now=NOW, live_after=NOW - TTL
    )
    got = await cache.get_idempotency_record(kind="item", key="k", not_before=NOW - TTL)
    assert got == IdempotencyRecord(target_id="second", request_hash="h2")


async def test_a_live_key_is_never_recorded_over(cache: UnifiedCache) -> None:
    await _record(cache, "item", "k", "first", NOW)
    with pytest.raises(ConflictError):
        await _record(cache, "item", "k", "second", NOW + timedelta(seconds=1))
    got = await cache.get_idempotency_record(kind="item", key="k", not_before=NOW - TTL)
    assert got is not None and got.target_id == "first"


async def test_purge_reports_how_many_expired(cache: UnifiedCache) -> None:
    await _record(cache, "item", "a", "1", NOW)
    await _record(cache, "item", "b", "2", NOW + timedelta(days=2))
    assert await cache.purge_idempotency_keys(before=NOW + timedelta(days=1)) == 1
    assert await _keys(cache) == {("item", "b")}


async def _database_before_0023(tmp_path: Path) -> Path:
    """A database an older server left: migrated to 0022, one key in the 0011 table shape."""
    older = tmp_path / "before_0023"
    older.mkdir()
    for sql in _MIGRATIONS_DIR.glob("*.sql"):
        if int(sql.stem.split("_", 1)[0]) < 23:
            shutil.copy(sql, older / sql.name)

    class _Before0023(UnifiedCache):
        _MIGRATIONS_DIR = older

    path = tmp_path / "old.db"
    cache = _Before0023(path=str(path))
    await cache.open()
    await cache.migrate()
    await cache._require_conn().execute(
        "INSERT INTO idempotency_keys VALUES ('call-1', 'item-1', ?)", (NOW.isoformat(),)
    )
    await cache.close()
    return path


@pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)
async def test_upgrade_keeps_existing_item_keys_without_a_fingerprint(tmp_path: Path) -> None:
    path = await _database_before_0023(tmp_path)

    upgraded = make_cache(str(path))
    await upgraded.open()
    try:
        await upgraded.migrate()
        assert 23 in await upgraded.list_schema_versions()
        got = await upgraded.get_idempotency_record(kind="item", key="call-1", not_before=NOW)
        assert got == IdempotencyRecord(target_id="item-1", request_hash=None)
        assert (
            await upgraded.get_idempotency_record(kind="project", key="call-1", not_before=NOW)
            is None
        )
    finally:
        await upgraded.close()


@pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)
async def test_upgrade_survives_a_stale_trigger_in_the_schema(tmp_path: Path) -> None:
    path = await _database_before_0023(tmp_path)
    cache = make_cache(str(path))
    await cache.open()
    await cache._require_conn().execute(
        "CREATE TRIGGER stale_ai AFTER INSERT ON items "
        "BEGIN INSERT INTO missing_fts(rowid) VALUES (new.rowid); END"
    )
    await cache.close()

    upgraded = make_cache(str(path))
    await upgraded.open()
    try:
        await upgraded.migrate()
        assert 23 in await upgraded.list_schema_versions()
    finally:
        await upgraded.close()
