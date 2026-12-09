"""Read snapshots: a read-only view of the database frozen at one moment, on its own connection."""

from __future__ import annotations

import asyncio
import copy
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import aiosqlite


class SnapshotMixin:
    """Open a WAL read snapshot beside the shared and writer connections."""

    if TYPE_CHECKING:
        _path: Path
        _conn: aiosqlite.Connection | None
        _writer: aiosqlite.Connection | None
        _readers: Any  # the base's reader pool; a snapshot view has none
        _tx_lock: asyncio.Lock

        async def _open_connection(self) -> aiosqlite.Connection: ...

    @asynccontextmanager
    async def read_snapshot(self) -> AsyncIterator[Self]:
        """This cache reading one point in time: later writes, from any connection, stay unseen.

        The view runs on a dedicated read-only connection inside a deferred transaction, so it
        never takes the write lock and never delays a writer; the connection is closed on exit.
        ``:memory:`` has one connection only, so there the view is the live cache.
        """
        if str(self._path) == ":memory:":
            yield self
            return
        conn = await self._open_connection()
        try:
            await conn.execute("PRAGMA query_only=ON")
            await conn.execute("BEGIN")
            # A deferred transaction fixes its snapshot at the first read.
            async with conn.execute("SELECT count(*) FROM sqlite_master") as cur:
                await cur.fetchone()
            view = copy.copy(self)
            view._conn = conn
            view._writer = None
            view._readers = None
            view._tx_lock = asyncio.Lock()
            yield view
        finally:
            await asyncio.shield(_close(conn))


async def _close(conn: aiosqlite.Connection) -> None:
    if conn.in_transaction:
        await conn.execute("ROLLBACK")
    await conn.close()


__all__ = ["SnapshotMixin"]
