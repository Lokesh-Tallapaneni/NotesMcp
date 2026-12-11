"""A driver error from a cache method (SQLite or Postgres) reaches the caller as an AdapterError."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError
from tests.databases import SQLITE_FILE_LOCK, make_cache

# SQLite's wording, then Postgres's.
_MISSING = "no such table|does not exist"


@pytest.fixture
async def cache(tmp_path: Path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@SQLITE_FILE_LOCK
async def test_a_locked_database_is_an_adapter_error(cache: UnifiedCache, tmp_path: Path) -> None:
    for conn in (cache._db._shared, cache._db._writer):
        assert conn is not None
        await conn.execute("PRAGMA busy_timeout=0")
    holder = sqlite3.connect(str(tmp_path / "u.db"), isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(AdapterError, match="database is locked") as caught:
            await cache.set_sync_checkpoint("k", "2026-01-01T00:00:00Z")
        assert isinstance(caught.value.__cause__, sqlite3.OperationalError)
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    await cache.set_sync_checkpoint("k", "2026-01-01T00:00:00Z")
    assert await cache.get_sync_checkpoint("k") == "2026-01-01T00:00:00Z"


async def test_a_missing_table_is_an_adapter_error(cache: UnifiedCache) -> None:
    await cache._require_conn().execute("DROP TABLE sync_checkpoints")
    with pytest.raises(AdapterError, match=_MISSING):
        await cache.get_sync_checkpoint("k")


async def test_inside_a_transaction_errors_are_adapter_errors_too(cache: UnifiedCache) -> None:
    await cache._require_conn().execute("DROP TABLE sync_checkpoints")
    async with cache.transaction(commit=False) as db:
        with pytest.raises(AdapterError, match=_MISSING):
            await db.execute("SELECT * FROM no_such_table")
        # Postgres refuses every later statement of a failed transaction, which is an error too.
        with pytest.raises(AdapterError, match=f"{_MISSING}|transaction is aborted"):
            await cache.get_sync_checkpoint("k")
