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


class _FakeConn:
    """Enough of a psycopg connection for the pool's bookkeeping."""

    closed = False
    broken = False

    class info:  # mirrors psycopg's attribute
        transaction_status = None

    async def close(self) -> None:
        self.closed = True


async def test_a_waiting_read_sleeps_until_a_connection_comes_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Before, a waiting read woke every 5 ms to look again.
    from notesmcp.storage.postgres import readers

    naps: list[float] = []
    real_sleep = asyncio.sleep

    async def counted(delay: float, *args: Any) -> Any:
        naps.append(delay)
        return await real_sleep(delay, *args)

    monkeypatch.setattr(readers.asyncio, "sleep", counted)
    only = _FakeConn()

    async def connect() -> Any:
        return only

    pool = ReaderPool(connect, size=1, wait_s=5, label="postgres", not_open_message="closed")
    async with pool.connection():
        waiting = asyncio.create_task(_borrow(pool))
        await real_sleep(0.1)
        assert not waiting.done()
    assert await asyncio.wait_for(waiting, 1) is only
    assert naps == []


async def test_closing_the_pool_ends_a_waiting_read() -> None:
    async def connect() -> Any:
        return _FakeConn()

    pool = ReaderPool(connect, size=1, wait_s=5, label="postgres", not_open_message="closed")
    async with pool.connection():
        waiting = asyncio.create_task(_borrow(pool))
        await asyncio.sleep(0.05)
        await pool.close()
        with pytest.raises(AdapterError, match="closed"):
            await asyncio.wait_for(waiting, 1)


async def _borrow(pool: ReaderPool) -> Any:
    async with pool.connection() as conn:
        return conn


@pytest.mark.parametrize("steps", range(6))
async def test_a_read_stopped_as_it_gets_its_connection_ends(steps: int) -> None:
    """On Python 3.11 the stop was lost: an agent stopped while it started ran on for ever."""
    pool = SqliteReaderPool([object()], label="sqlite")

    async def read() -> None:
        async with pool.lend():
            await asyncio.Event().wait()

    task = asyncio.create_task(read())
    for _ in range(steps):
        await asyncio.sleep(0)
    task.cancel()
    done, _ = await asyncio.wait([task], timeout=2)
    if not done:
        task.cancel()
    assert done
