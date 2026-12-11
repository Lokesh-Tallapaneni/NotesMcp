"""The ``database`` fixture every contract test runs against, on SQLite and on Postgres."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.storage.contract import Database
from notesmcp.storage.sqlite.driver import SqliteDatabase
from tests.databases import fresh_postgres_dsn


async def _open(kind: str, tmp_path: Path, request: pytest.FixtureRequest) -> Database:
    if kind == "sqlite":
        return SqliteDatabase(tmp_path / "contract.db")
    from notesmcp.storage.postgres.driver import PostgresDatabase

    container = request.getfixturevalue("postgres_container")
    return PostgresDatabase(await fresh_postgres_dsn(container))


@pytest.fixture(params=["sqlite", "postgres"])
async def database(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Database]:
    db = await _open(request.param, tmp_path, request)
    await db.open()
    await db.execute("CREATE TABLE t (id TEXT PRIMARY KEY, n INTEGER)")
    try:
        yield db
    finally:
        await db.close()
