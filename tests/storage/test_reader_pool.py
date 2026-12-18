"""Postgres readers belong to no event loop: a database opened in one loop is read and closed
from another (a test client serves requests on its own loop), and a busy pool says so."""

from __future__ import annotations

import asyncio
from typing import Any

import psycopg
import pytest

from notesmcp.core.errors import AdapterError
from notesmcp.storage.base import ReaderPool as SqliteReaderPool
from notesmcp.storage.postgres.driver import PostgresDatabase
from notesmcp.storage.postgres.readers import ReaderPool
from tests.databases import fresh_postgres_dsn


def test_a_database_opened_in_one_loop_reads_and_closes_from_another(
    postgres_container: Any,
) -> None:
    db = PostgresDatabase(asyncio.run(fresh_postgres_dsn(postgres_container)))
    asyncio.run(db.open())
    row = asyncio.run(db.fetch_one("SELECT 1"))
    asyncio.run(db.close())
    assert row is not None and row[0] == 1
    assert not db.is_open


async def test_a_pool_whose_connections_stay_busy_names_the_wait(postgres_container: Any) -> None:
    dsn = await fresh_postgres_dsn(postgres_container)

    async def connect() -> psycopg.AsyncConnection[Any]:
        return await psycopg.AsyncConnection.connect(dsn, autocommit=True)

    pool = ReaderPool(connect, size=1, wait_s=0.1, label="postgres", not_open_message="closed")
    async with pool.connection():
        with pytest.raises(AdapterError, match="all 1 read connections stayed busy"):
            async with pool.connection():
                pass
    async with pool.connection() as conn:
        assert (await (await conn.execute("SELECT 2")).fetchone()) == (2,)
    await pool.close()
    with pytest.raises(AdapterError, match="closed"):
        async with pool.connection():
            pass


async def test_a_sqlite_read_waits_for_a_busy_reader_only_so_long() -> None:
    # Before, a read waited for a free reader for ever, so held readers froze every read.
    pool = SqliteReaderPool(["only"], label="sqlite", wait_s=0.1)
    async with pool.lend():
        with pytest.raises(AdapterError, match="all 1 read connections stayed busy for 0 s"):
            async with pool.lend():
                pass
    async with pool.lend() as conn:
        assert conn == "only"
