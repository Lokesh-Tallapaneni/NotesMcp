"""Two edge cases of the transactional migration runner."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError

_TWO_BLOCKS = (
    "-- BLOCK:first\nINSERT INTO marker(v) VALUES ('first');\n-- END_BLOCK\n"
    "-- BLOCK:second\nINSERT INTO marker(v) VALUES ('second');\n-- END_BLOCK\n"
)


class _ConnWhoseFirstBlockRollsBackTheTransaction:
    """Forwards to the real connection; the 'first' block ends the transaction and fails."""

    def __init__(self, real: Any) -> None:
        self._real = real

    @property
    def in_transaction(self) -> bool:
        return bool(self._real.in_transaction)

    def execute(self, sql: str, *args: Any, **kwargs: Any) -> Any:
        if "'first'" in sql:
            return self._fail()
        return self._real.execute(sql, *args, **kwargs)

    async def _fail(self) -> None:
        await self._real.execute("ROLLBACK")
        raise sqlite3.OperationalError("disk I/O error")


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = UnifiedCache(path=str(tmp_path / "m.db"))
    await cache.open()
    await cache.migrate()
    conn = cache._require_conn()
    await conn.execute("CREATE TABLE marker (v TEXT)")
    await conn.execute("CREATE TABLE first (x)")
    await conn.execute("CREATE TABLE second (x)")
    return cache


async def test_a_skipped_block_that_rolled_back_the_transaction_stops_the_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = await _open(tmp_path)
    try:
        real = cache._require_conn()
        await real.execute("BEGIN IMMEDIATE")
        wrapped = _ConnWhoseFirstBlockRollsBackTheTransaction(real)
        monkeypatch.setattr(cache, "_require_conn", lambda: wrapped)
        with pytest.raises(sqlite3.OperationalError):
            await cache._run_migration_0002(_TWO_BLOCKS)
        async with real.execute("SELECT count(*) FROM marker") as cur:
            assert (await cur.fetchone())[0] == 0, "the later block must not run on its own"
    finally:
        await cache.close()


async def test_a_lock_held_past_the_busy_timeout_is_an_adapter_error(tmp_path: Path) -> None:
    path = tmp_path / "locked.db"
    cache = UnifiedCache(path=str(path))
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
