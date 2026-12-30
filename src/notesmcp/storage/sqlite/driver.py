"""The SQLite driver: aiosqlite, WAL, one writer plus a pool of four readers."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar, Self

import aiosqlite

from notesmcp.core.errors import AdapterError, ConfigError, ValidationError
from notesmcp.storage.base import DriverBase
from notesmcp.storage.contract import Backend, Cursor, Params, Row
from notesmcp.storage.file_lock import FileLock
from notesmcp.storage.sqlite.errors import translate
from notesmcp.storage.sqlite.functions import register_functions
from notesmcp.storage.sqlite.search import SqliteSearch

logger = logging.getLogger(__name__)

# The first with IS DISTINCT FROM, which the SQL shared with Postgres uses.
_MIN_SQLITE = (3, 39, 0)

# Rows sampled per index by ANALYZE; SQLite suggests 100 to 1000.
_ANALYSIS_LIMIT = 400

# Reader connections for a file database; more concurrent reads wait for a free one.
READER_CONNECTIONS = 4
# Beside the database file: held by the one process that runs the timed syncs and the jobs.
BACKGROUND_LOCK_SUFFIX = ".background.lock"

_TRANSACTION_CONTROL = frozenset(
    {"BEGIN", "BEGIN TRANSACTION", "COMMIT", "COMMIT TRANSACTION", "END", "END TRANSACTION"}
)


def _strip_leading_comments(statement: str) -> str:
    text = statement.lstrip()
    while text.startswith(("--", "/*")):
        if text.startswith("--"):
            _, _, text = text.partition("\n")
        else:
            _, _, text = text.partition("*/")
        text = text.lstrip()
    return text


def split_statements(sql: str) -> list[str]:
    """Split a script into statements; a trigger body with inner semicolons stays whole.

    A script's own BEGIN/COMMIT is dropped: it runs inside the caller's block.
    """
    statements: list[str] = []
    start = 0
    for index, char in enumerate(sql):
        if char == ";" and sqlite3.complete_statement(sql[start : index + 1]):
            statements.append(sql[start : index + 1])
            start = index + 1
    statements.append(sql[start:])
    kept = []
    for statement in statements:
        body = _strip_leading_comments(statement).rstrip().rstrip(";").strip()
        if body and " ".join(body.upper().split()) not in _TRANSACTION_CONTROL:
            kept.append(statement)
    return kept


class _SqliteCursor:
    """An open result whose failures arrive as ``core/errors`` types."""

    __slots__ = ("_backend", "_cur")

    def __init__(self, cur: aiosqlite.Cursor, backend: str) -> None:
        self._cur = cur
        self._backend = backend

    async def fetchone(self) -> Row | None:
        try:
            return await self._cur.fetchone()
        except sqlite3.Error as e:
            raise translate(e, backend=self._backend) from e

    async def fetchall(self) -> list[Row]:
        try:
            return list(await self._cur.fetchall())
        except sqlite3.Error as e:
            raise translate(e, backend=self._backend) from e

    def __aiter__(self) -> AsyncIterator[Row]:
        return self._rows()

    async def _rows(self) -> AsyncIterator[Row]:
        try:
            async for row in self._cur:
                yield row
        except sqlite3.Error as e:
            raise translate(e, backend=self._backend) from e


class SqliteDatabase(DriverBase[aiosqlite.Connection]):
    """A SQLite file (or ``:memory:``) behind the ``Database`` contract."""

    backend: ClassVar[Backend] = Backend.SQLITE
    _BEGIN: ClassVar[str] = "BEGIN IMMEDIATE"

    def __init__(
        self,
        path: Path,
        *,
        label: str = "sqlite",
        not_open_message: str = "database not opened",
        on_connect: Callable[[aiosqlite.Connection], Awaitable[None]] | None = None,
        keep_migration_backups: int = 3,
        busy_timeout_ms: int = 5000,
    ) -> None:
        super().__init__(label=label, not_open_message=not_open_message)
        self.path = path
        self._busy_timeout_ms = busy_timeout_ms
        self._on_connect = on_connect
        self._keep_migration_backups = keep_migration_backups
        self._background: FileLock | None = None

    @property
    def in_memory(self) -> bool:
        return str(self.path) == ":memory:"

    @property
    def search(self) -> SqliteSearch:
        return SqliteSearch(self)

    def index_hint(self, index: str) -> str:
        return f"INDEXED BY {index}"

    async def open(self) -> None:
        if sqlite3.sqlite_version_info < _MIN_SQLITE:
            raise ConfigError(
                f"This Python uses SQLite {sqlite3.sqlite_version}; NotesMCP needs SQLite 3.39 or "
                "newer. Install NotesMCP with a Python that uv manages "
                "(`uv tool install --managed-python .`), which brings its own"
            )
        if not self.in_memory:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        await super().open()

    @property
    def background_lock_path(self) -> Path:
        return Path(f"{self.path}{BACKGROUND_LOCK_SUFFIX}")

    def claim_background_work(self) -> bool:
        """Held through a lock file beside the database; kept until :meth:`close`."""
        if self.in_memory or self._background is not None:
            return True
        self._background = FileLock.acquire(self.background_lock_path)
        return self._background is not None

    async def refresh_planner_stats(self) -> None:
        """``PRAGMA optimize`` over every table, sampling at most ``_ANALYSIS_LIMIT`` rows per
        index, so a large database is analyzed in milliseconds."""
        await self.run_script(f"PRAGMA analysis_limit={_ANALYSIS_LIMIT}; PRAGMA optimize=0x10002")

    async def close(self) -> None:
        # SQLite's advice: optimize before closing, for the tables this process queried.
        if self._writer is not None and not self.in_memory:
            try:
                await self._writer.execute("PRAGMA optimize")
            except sqlite3.Error:
                logger.warning("PRAGMA optimize on close failed", exc_info=True)
        await super().close()
        if self._background is not None:
            self._background.release()
            self._background = None

    def _reader_count(self) -> int:
        return 0 if self.in_memory else READER_CONNECTIONS

    async def _connect(self) -> aiosqlite.Connection:
        try:
            return await self._configured_connection()
        except sqlite3.Error as e:
            raise translate(e, backend=self.label) from e

    async def _configured_connection(self) -> aiosqlite.Connection:
        conn = await aiosqlite.connect(self.path, isolation_level=None)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute("PRAGMA synchronous=NORMAL")
        # The web app, background sync and stdio MCP sessions share the file: wait for a lock
        # (5 s by default) before answering DatabaseBusyError instead of failing at once.
        await conn.execute(f"PRAGMA busy_timeout={int(self._busy_timeout_ms)}")
        await register_functions(conn)
        if self._on_connect is not None:
            await self._on_connect(conn)
        return conn

    async def _disconnect(self, conn: aiosqlite.Connection) -> None:
        await conn.close()

    def _conn_in_transaction(self, conn: aiosqlite.Connection) -> bool:
        return conn.in_transaction

    # A write's cursor is left to the garbage collector: closing it would cost a second hand-off
    # to the database thread for every statement.
    async def _run(self, conn: aiosqlite.Connection, sql: str, params: Params) -> int:
        try:
            return (await conn.execute(sql, params)).rowcount
        except sqlite3.Error as e:
            raise translate(e, backend=self.label) from e

    async def _run_many(self, conn: aiosqlite.Connection, sql: str, rows: Iterable[Params]) -> int:
        try:
            return (await conn.executemany(sql, rows)).rowcount
        except sqlite3.Error as e:
            raise translate(e, backend=self.label) from e

    @asynccontextmanager
    async def _query(
        self, conn: aiosqlite.Connection, sql: str, params: Params
    ) -> AsyncIterator[Cursor]:
        try:
            cur = await conn.execute(sql, params)
        except sqlite3.Error as e:
            raise translate(e, backend=self.label) from e
        try:
            yield _SqliteCursor(cur, self.label)
        finally:
            await cur.close()

    async def _fetch(
        self, conn: aiosqlite.Connection, sql: str, params: Params, *, one: bool
    ) -> list[Row]:
        async with self._query(conn, sql, params) as cur:
            if one:
                row = await cur.fetchone()
                return [] if row is None else [row]
            return await cur.fetchall()

    async def _iterate(
        self, conn: aiosqlite.Connection, sql: str, params: Params
    ) -> AsyncIterator[Row]:
        async with self._query(conn, sql, params) as cur:
            async for row in cur:
                yield row

    def _split_script(self, sql: str) -> list[str]:
        return split_statements(sql)

    async def backup_to(self, dest: Path) -> None:
        """Write a consistent online copy of the database to ``dest`` (never overwrites)."""
        if dest.exists():
            raise ValidationError(
                field="backup",
                reason=f"{dest} already exists; name a new file (a backup never overwrites)",
            )
        if not dest.parent.is_dir():
            raise ValidationError(
                field="backup", reason=f"the folder {dest.parent} does not exist; create it first"
            )
        conn = self.connection()
        try:
            target = sqlite3.connect(str(dest))
            try:
                await conn.backup(target)
            finally:
                target.close()
        except sqlite3.Error as exc:
            # A half-written copy is no backup, and it would make the retry say "already exists".
            dest.unlink(missing_ok=True)
            raise AdapterError(
                backend="sqlite", message=f"could not write the backup to {dest}: {exc}"
            ) from exc

    @asynccontextmanager
    async def migration_block(self, *, rebuild: bool) -> AsyncIterator[Self]:
        if not rebuild:
            async with self.transaction():
                yield self
            return
        if self.current_block() is not None:
            raise AdapterError(backend=self.label, message="a rebuild cannot run inside a block")
        # SQLite ignores this pragma inside a transaction, so it is set before BEGIN.
        conn = await self._writer_ready()
        await self._run_to_completion(conn, "PRAGMA foreign_keys=OFF")
        try:
            async with self.transaction():
                yield self
                broken = await self.fetch_all("PRAGMA foreign_key_check")
                if broken:
                    tables = sorted({str(r[0]) for r in broken})
                    raise AdapterError(
                        backend=self.label,
                        message=f"the rebuild left rows pointing at nothing in {', '.join(tables)}",
                    )
        finally:
            await self._run_to_completion(conn, "PRAGMA foreign_keys=ON")

    async def backup_before_migrate(self, target_version: int) -> str | None:
        """Copy the file aside before upgrading its schema; keep the newest few."""
        if self.in_memory:
            return None
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        dest = Path(f"{self.path}.pre-migrate-v{target_version}-{stamp}.bak")
        await self.backup_to(dest)
        logger.info("pre_migrate_backup", extra={"path": str(dest), "target": target_version})
        # Newest last by the timestamp in the name; "v10" would sort before "v9" by name alone.
        old = sorted(
            self.path.parent.glob(f"{self.path.name}.pre-migrate-*.bak"),
            key=lambda p: p.name.removesuffix(".bak").rsplit("-", 1)[-1],
        )
        for stale in old[: -self._keep_migration_backups]:
            stale.unlink(missing_ok=True)
        return str(dest)

    @asynccontextmanager
    async def read_snapshot(self) -> AsyncIterator[SqliteDatabase]:
        """A read-only view frozen at one moment, on a connection of its own (closed on exit).

        It runs inside a deferred transaction, so it never takes the write lock. ``:memory:``
        has one connection only, so there the view is the live database.
        """
        if self.in_memory:
            yield self
            return
        conn = await self._connect()
        try:
            await conn.execute("PRAGMA query_only=ON")
            await conn.execute("BEGIN")
            # A deferred transaction fixes its snapshot at the first read.
            async with conn.execute("SELECT count(*) FROM sqlite_master") as cur:
                await cur.fetchone()
            view = SqliteDatabase(
                self.path, label=self.label, not_open_message=self._not_open_message
            )
            view._shared = conn
            yield view
        finally:
            await asyncio.shield(_close_snapshot(conn))


async def _close_snapshot(conn: aiosqlite.Connection) -> None:
    if conn.in_transaction:
        await conn.execute("ROLLBACK")
    await conn.close()


__all__ = ["BACKGROUND_LOCK_SUFFIX", "READER_CONNECTIONS", "SqliteDatabase", "split_statements"]
