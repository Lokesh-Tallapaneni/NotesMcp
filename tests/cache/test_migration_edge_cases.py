"""Two edge cases of the transactional migration runner."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError
from notesmcp.storage.sqlite.driver import SqliteDatabase
from tests.databases import SQLITE_FILE_LOCK, make_cache

_TWO_BLOCKS = (
    "-- BLOCK:first\nINSERT INTO marker(v) VALUES ('first');\n-- END_BLOCK\n"
    "-- BLOCK:second\nINSERT INTO marker(v) VALUES ('second');\n-- END_BLOCK\n"
)


def _first_block_ends_the_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    """The 'first' block fails the way a disk error does: SQLite rolls the transaction back."""
    real_run = SqliteDatabase._run

    async def run(self: SqliteDatabase, conn: Any, sql: str, params: Any) -> int:
        if "'first'" in sql:
            await conn.execute("ROLLBACK")
            raise AdapterError(backend=self.label, message="disk I/O error")
        return await real_run(self, conn, sql, params)

    monkeypatch.setattr(SqliteDatabase, "_run", run)


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = make_cache(str(tmp_path / "m.db"))
    await cache.open()
    await cache.migrate()
    conn = cache._require_conn()
    await conn.execute("CREATE TABLE marker (v TEXT)")
    await conn.execute("CREATE TABLE first (x)")
    await conn.execute("CREATE TABLE second (x)")
    return cache


@pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)
async def test_a_skipped_block_that_rolled_back_the_transaction_stops_the_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = await _open(tmp_path)
    try:
        _first_block_ends_the_transaction(monkeypatch)
        with pytest.raises(AdapterError, match="disk I/O error"):
            async with cache.transaction():
                await cache._run_migration_0002(_TWO_BLOCKS)
        rows = await cache._db.fetch_all("SELECT v FROM marker")
        assert rows == [], "the later block must not run on its own"
    finally:
        await cache.close()


@SQLITE_FILE_LOCK
async def test_a_lock_held_past_the_busy_timeout_is_an_adapter_error(tmp_path: Path) -> None:
    path = tmp_path / "locked.db"
    cache = make_cache(str(path))
    await cache.open()
    await cache._require_conn().execute("PRAGMA busy_timeout=50")
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(AdapterError):
            await cache.migrate()
    finally:
        holder.execute("ROLLBACK")
        holder.close()
        await cache.close()
