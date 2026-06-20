from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter


@pytest_asyncio.fixture
async def adapter(tmp_path: Path) -> AsyncIterator[SQLiteAdapter]:
    a = SQLiteAdapter(path=tmp_path / "notes.db")
    await a.open()
    await a.migrate()
    yield a
    await a.close()


async def test_open_creates_file(tmp_path: Path) -> None:
    db = tmp_path / "notes.db"
    a = SQLiteAdapter(path=db)
    await a.open()
    await a.migrate()
    assert db.exists()
    await a.close()


async def test_migrate_is_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "notes.db"
    a1 = SQLiteAdapter(path=db)
    await a1.open()
    await a1.migrate()
    await a1.close()
    a2 = SQLiteAdapter(path=db)
    await a2.open()
    await a2.migrate()
    await a2.close()


async def test_pragmas_applied(tmp_path: Path) -> None:
    db = tmp_path / "notes.db"
    a = SQLiteAdapter(path=db)
    await a.open()
    await a.migrate()
    conn = a._require_conn()
    async with conn.execute("PRAGMA journal_mode") as cur:
        journal_row = await cur.fetchone()
    async with conn.execute("PRAGMA foreign_keys") as cur:
        fk_row = await cur.fetchone()
    await a.close()
    assert journal_row is not None
    assert fk_row is not None
    assert str(journal_row[0]).lower() == "wal"
    assert fk_row[0] == 1


async def test_schema_version_recorded(adapter: SQLiteAdapter) -> None:
    versions = await adapter.schema_versions()
    assert versions == [1]
