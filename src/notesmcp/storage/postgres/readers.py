"""The reader connections a Postgres database lends, kept idle between reads.

A pool of our own rather than psycopg_pool's: that one runs worker tasks on the event loop that
opened it, so a database opened in one loop and used or closed from another waits on workers that
never run. This one holds no task and no loop-bound primitive: a read that waits for a connection
parks on a future of its own loop, and a connection coming back wakes it on that loop.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import psycopg
from psycopg.pq import TransactionStatus

from notesmcp.core.errors import AdapterError

# A connection idle longer than this is checked before it is lent (hosts end idle sessions).
CHECK_AFTER_S = 30.0

Connection = psycopg.AsyncConnection[Any]


async def is_alive(conn: Connection) -> bool:
    """True when the server still answers on ``conn``."""
    try:
        await conn.execute("")
    except psycopg.Error:
        return False
    return True


class ReaderPool:
    """Up to ``size`` reader connections, opened on demand and reused, checked after idling."""

    def __init__(
        self,
        connect: Callable[[], Awaitable[Connection]],
        *,
        size: int,
        wait_s: float,
        label: str,
        not_open_message: str,
    ) -> None:
        self._connect = connect
        self._size = size
        self._wait_s = wait_s
        self._label = label
        self._not_open_message = not_open_message
        self._idle: list[tuple[Connection, float]] = []
        self._lent = 0
        self._closed = False
        self._waiters: deque[asyncio.Future[None]] = deque()

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Connection]:
        conn = await self._take()
        try:
            yield conn
        finally:
            await self._give_back(conn)

    async def close(self) -> None:
        """Close the idle connections; a lent one is closed when it comes back."""
        self._closed = True
        idle, self._idle = self._idle, []
        for conn, _ in idle:
            await conn.close()
        while self._waiters:
            self._wake_one()

    async def _take(self) -> Connection:
        deadline = time.monotonic() + self._wait_s
        while True:
            if self._closed:
                raise AdapterError(backend=self._label, message=self._not_open_message)
            while self._idle:
                conn, used = self._idle.pop()
                stale = time.monotonic() - used > CHECK_AFTER_S and not await is_alive(conn)
                if conn.closed or conn.broken or stale:
                    await conn.close()
                    continue
                self._lent += 1
                return conn
            if self._lent < self._size:
                self._lent += 1
                try:
                    return await self._connect()
                except BaseException:
                    self._lent -= 1
                    raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AdapterError(
                    backend=self._label,
                    message=f"all {self._size} read connections stayed busy for "
                    f"{self._wait_s:.0f} s",
                )
            await self._wait(remaining)

    async def _wait(self, timeout: float) -> None:
        """Until a connection comes back (or the pool closes), at most ``timeout`` seconds."""
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._waiters.append(waiter)
        try:
            async with asyncio.timeout(timeout):
                await waiter
        except TimeoutError:
            pass
        except BaseException:
            # Woken, then cancelled before taking the connection: hand the wake on.
            if waiter.done() and not waiter.cancelled():
                self._wake_one()
            raise
        finally:
            if waiter in self._waiters:
                self._waiters.remove(waiter)

    def _wake_one(self) -> None:
        """Wake the longest waiting read, on its own loop; one whose loop is gone is skipped."""
        while self._waiters:
            waiter = self._waiters.popleft()
            if waiter.done():
                continue
            try:
                waiter.get_loop().call_soon_threadsafe(_resolve, waiter)
            except RuntimeError:
                continue
            return

    async def _give_back(self, conn: Connection) -> None:
        self._lent -= 1
        try:
            await self._keep_or_close(conn)
        finally:
            # A slot is free either way: kept idle, or room to open a new connection.
            self._wake_one()

    async def _keep_or_close(self, conn: Connection) -> None:
        if self._closed or conn.closed or conn.broken:
            await conn.close()
            return
        if conn.info.transaction_status in (TransactionStatus.INTRANS, TransactionStatus.INERROR):
            try:
                await conn.rollback()
            except psycopg.Error:
                await conn.close()
                return
        self._idle.append((conn, time.monotonic()))


def _resolve(waiter: asyncio.Future[None]) -> None:
    if not waiter.done():
        waiter.set_result(None)


__all__ = ["CHECK_AFTER_S", "ReaderPool", "is_alive"]
