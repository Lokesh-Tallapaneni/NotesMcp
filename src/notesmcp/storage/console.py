"""Raw SQL through a ``Database``, shaped like an aiosqlite connection: the test aid behind
``UnifiedCache.connect()`` on a backend whose own connection speaks another dialect."""

from __future__ import annotations

from collections.abc import AsyncIterator, Generator, Iterable
from typing import Any

from notesmcp.storage.contract import Database, Params, Row

_READS = ("SELECT", "WITH", "VALUES")


class _Result:
    """Rows already fetched, read like a cursor."""

    def __init__(self, rows: list[Row], rowcount: int) -> None:
        self._rows = rows
        self.rowcount = rowcount

    async def fetchone(self) -> Row | None:
        return self._rows.pop(0) if self._rows else None

    async def fetchall(self) -> list[Row]:
        rows, self._rows = self._rows, []
        return rows

    async def __aiter__(self) -> AsyncIterator[Row]:
        while self._rows:
            yield self._rows.pop(0)


class _Call:
    """One statement: awaited it runs and returns a cursor; ``async with`` gives the cursor."""

    def __init__(self, db: Database, sql: str, params: Params) -> None:
        self._db, self._sql, self._params = db, sql, params

    async def _run(self) -> _Result:
        if self._sql.lstrip().upper().startswith(_READS):
            rows = await self._db.fetch_all(self._sql, self._params)
            return _Result(rows, len(rows))
        return _Result([], await self._db.execute(self._sql, self._params))

    def __await__(self) -> Generator[Any, None, _Result]:
        return self._run().__await__()

    async def __aenter__(self) -> _Result:
        return await self._run()

    async def __aexit__(self, *exc: object) -> None:
        return None


class SqlConsole:
    """``execute``, ``executemany`` and ``commit`` over a ``Database`` (each statement commits)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def execute(self, sql: str, params: Params = ()) -> _Call:
        return _Call(self._db, sql, params)

    async def executemany(self, sql: str, rows: Iterable[Params]) -> int:
        return await self._db.executemany(sql, rows)

    async def commit(self) -> None:
        return None


__all__ = ["SqlConsole"]
