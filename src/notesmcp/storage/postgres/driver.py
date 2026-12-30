"""A Postgres server behind the ``Database`` contract (psycopg 3, async).

One writer connection runs every block under the shared write lock and holds a session advisory
lock, so a second server on the same database is refused instead of interleaving writes. Reads
borrow a connection (``readers.ReaderPool``) in autocommit READ COMMITTED; one idle long enough
for the host to have ended it (a scale-to-zero host) is checked and replaced, not handed out.

A host that starts the new instance before it stops the old one (Render) would be refused for
ever, so with ``handoff_wait_s`` both servers hand the database over instead: the newcomer holds
a second advisory lock while it waits, the holder sees it, stops writing and timed work and
releases the server lock. It never takes the database back: its sources, webhook batches and
settings in memory may be older than what the replacement saved meanwhile. When the replacement
goes away without the database, it says so (``wait_until_abandoned``) and the server exits, so
the host starts it again with the current state.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Iterable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from contextvars import ContextVar
from importlib import resources
from pathlib import Path
from typing import Any, ClassVar, Self, TypeVar

import psycopg
from psycopg.pq import TransactionStatus

from notesmcp.core.errors import (
    AdapterError,
    ConfigError,
    DatabaseBusyError,
    NotesMCPError,
    ValidationError,
)
from notesmcp.storage.base import DriverBase
from notesmcp.storage.contract import Backend, Cursor, Database, Params, Row
from notesmcp.storage.migrations import newer_schema_error
from notesmcp.storage.portable import to_pyformat
from notesmcp.storage.postgres.errors import translate
from notesmcp.storage.postgres.readers import CHECK_AFTER_S, ReaderPool, is_alive
from notesmcp.storage.postgres.search import PostgresSearch

T = TypeVar("T")

logger = logging.getLogger(__name__)

# "NOTESMCP" in ASCII: the session lock that marks this database as one server's.
_SERVER_LOCK = 0x4E4F5445534D4350
# "NMCPHAND": held by the one server waiting for the holder to hand the database over.
_HANDOFF_LOCK = 0x4E4D435048414E44
# How often a waiting server tries the server lock and a holder looks for a waiting server.
_HANDOFF_POLL_S = 0.5
# How long a holder lets provider writes already running finish before it hands over anyway.
_DRAIN_S = 30
_HELD_ELSEWHERE = "another NotesMCP server is using this database (it holds the write lock)"
_HANDING_OVER = "this server is handing over the database to its replacement; try again in a moment"
# A bigint advisory lock shows in pg_locks as its high and low 32 bits; pg_locks lists the whole
# cluster, and advisory locks belong to one database, so only this database's waiter counts.
_WAITER_SQL = (
    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted "
    "AND classid::bigint = ? AND objid::bigint = ? AND objsubid = 1 "
    "AND database = (SELECT oid FROM pg_database WHERE datname = current_database()))"
)
# The database whose write in flight the current task runs inside, so a nested one is no second.
_WRITE_IN_FLIGHT: ContextVar[object | None] = ContextVar("notesmcp_write_in_flight", default=None)
_MIN_SERVER = 160000
_CONNECT_TIMEOUT_S = 10
# NotesMCP's own schema: hosts grant their API roles rights on ``public`` (Supabase's anon key).
SCHEMA = "notesmcp"
_SESSION = (
    f"SET search_path = {SCHEMA}",
    "SET lock_timeout = '5s'",
    "SET statement_timeout = '30s'",
    "SET TimeZone = 'UTC'",
)


class PgRow(tuple[Any, ...]):
    """A row read by position, by column name, or as ``dict(row)``."""

    __slots__ = ()
    _names: ClassVar[dict[str, int]]

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            return super().__getitem__(self._names[key])
        return super().__getitem__(key)

    def keys(self) -> list[str]:
        return list(self._names)


def _row_factory(cursor: Any) -> Any:
    names = {c.name: i for i, c in enumerate(cursor.description or ())}
    row_type = type("PgRow", (PgRow,), {"_names": names})
    return row_type


async def _configure(conn: psycopg.AsyncConnection[Any]) -> None:
    for statement in _SESSION:
        await conn.execute(statement)


def _statement(sql: str, params: Params) -> tuple[str, Any]:
    # Without parameters psycopg must not look for placeholders: a literal % stays as written.
    if not params:
        return sql, None
    return to_pyformat(sql), params


# Rows a streamed read fetches per round trip.
_STREAM_PAGE_ROWS = 500
_stream_ids = itertools.count()


class _PgCursor:
    """An open result whose failures arrive as ``core/errors`` types."""

    __slots__ = ("_backend", "_cur")

    def __init__(self, cur: psycopg.AsyncCursor[Any], backend: str) -> None:
        self._cur = cur
        self._backend = backend

    async def fetchone(self) -> Row | None:
        try:
            row: Row | None = await self._cur.fetchone()
            return row
        except psycopg.Error as e:
            raise translate(e, backend=self._backend) from e

    async def fetchall(self) -> list[Row]:
        try:
            return list(await self._cur.fetchall())
        except psycopg.Error as e:
            raise translate(e, backend=self._backend) from e

    def __aiter__(self) -> AsyncIterator[Row]:
        return self._rows()

    async def _rows(self) -> AsyncIterator[Row]:
        try:
            async for row in self._cur:
                yield row
        except psycopg.Error as e:
            raise translate(e, backend=self._backend) from e


class PostgresDatabase(DriverBase[psycopg.AsyncConnection[Any]]):
    """A Postgres database (16 or newer) behind the ``Database`` contract."""

    backend: ClassVar[Backend] = Backend.POSTGRES

    def __init__(
        self,
        dsn: str,
        *,
        label: str = "postgres",
        not_open_message: str = "database not opened",
        pool_max: int = 5,
        handoff_wait_s: int = 0,
    ) -> None:
        super().__init__(label=label, not_open_message=not_open_message)
        self._dsn = dsn
        # The writer and the shared connection are two; the rest read.
        self._pool_size = max(1, pool_max - 2)
        self._pool: ReaderPool | None = None
        self._writer_used = time.monotonic()
        # 0: refuse while another server holds the database, and never hand it over.
        self._handoff_wait_s = handoff_wait_s
        self._handed_over = False
        self._watcher: asyncio.Task[None] | None = None
        # Writes reaching a provider that are still running; a handoff waits for them.
        self._in_flight = 0
        self._drained = asyncio.Event()
        self._drained.set()
        self._stepping_down = False
        # Moves on the handover; see ``get_ownership_epoch``.
        self._epoch = 0
        # Set when this server handed the database over and its replacement left without it.
        self._abandoned = asyncio.Event()
        # Polls the watcher finished, for tests that must know one ran.
        self.handoff_checks = 0

    # --- lifecycle ---------------------------------------------------------------------------

    def _reader_count(self) -> int:
        return 0

    async def open(self) -> None:
        self._writer = await self._connect()
        try:
            await self._check_server(self._writer)
            await self._claim_database(self._writer)
            await self._create_schema(self._writer)
            # Before the functions are reinstalled: a database a newer NotesMCP upgraded keeps
            # its own functions (and the indexes built on them) when this one refuses it.
            await self._refuse_newer_schema(self._writer)
            await self._install_functions(self._writer)
            self._shared = await self._connect()
            self._pool = ReaderPool(
                self._connect,
                size=self._pool_size,
                wait_s=_CONNECT_TIMEOUT_S,
                label=self.label,
                not_open_message=self._not_open_message,
            )
        except BaseException:
            await self.close()
            raise
        self._writer_used = time.monotonic()
        if self._handoff_wait_s:
            self._watcher = asyncio.create_task(
                self._watch_for_replacement(), name="postgres-handoff-watch"
            )

    async def close(self) -> None:
        if self._watcher is not None:
            self._watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watcher
            self._watcher = None
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
        await super().close()

    @property
    def is_open(self) -> bool:
        return self._writer is not None

    @property
    def search(self) -> PostgresSearch:
        return PostgresSearch(self)

    async def refresh_planner_stats(self) -> None:
        """Nothing: autovacuum already analyzes each table as it changes."""

    def claim_background_work(self) -> bool:
        """While this server holds the database: ``open`` took the lock that keeps others off.

        A server that handed the database over to its replacement leaves the timed work to it.
        """
        return not self._handed_over

    def is_writable(self) -> bool:
        return not self._handed_over

    def ensure_accepts_writes(self) -> None:
        if not self.is_writable():
            raise DatabaseBusyError(backend=self.label, message=_HANDING_OVER)

    @asynccontextmanager
    async def claim_write(self) -> AsyncIterator[None]:
        """A write and its record; a handoff waits for it, and refuses new ones.

        One already running in this task (a write calling another) just goes on.
        """
        if _WRITE_IN_FLIGHT.get() is self:
            yield
            return
        if self._stepping_down:
            raise DatabaseBusyError(backend=self.label, message=_HANDING_OVER)
        self.ensure_accepts_writes()
        self._in_flight += 1
        self._drained.clear()
        token = _WRITE_IN_FLIGHT.set(self)
        try:
            yield
        finally:
            _WRITE_IN_FLIGHT.reset(token)
            self._write_ended()

    def claim_write_for(self, work: Awaitable[T]) -> Awaitable[T]:
        # Counted now, while the write that starts it still runs, so the count never dips to 0.
        self._in_flight += 1
        self._drained.clear()

        async def carried() -> T:
            try:
                return await work
            finally:
                self._write_ended()

        return carried()

    def get_ownership_epoch(self) -> int:
        return self._epoch

    async def wait_until_abandoned(self) -> None:
        await self._abandoned.wait()

    def _write_ended(self) -> None:
        self._in_flight -= 1
        if not self._in_flight:
            self._drained.set()

    def index_hint(self, index: str) -> str:
        # Postgres has no per-query index hint; its planner picks from the statistics.
        return ""

    def _connect_kwargs(self) -> dict[str, Any]:
        return {
            "autocommit": True,
            "connect_timeout": _CONNECT_TIMEOUT_S,
            "row_factory": _row_factory,
        }

    async def _connect(self) -> psycopg.AsyncConnection[Any]:
        try:
            conn = await psycopg.AsyncConnection.connect(self._dsn, **self._connect_kwargs())
            await _configure(conn)
        except psycopg.Error as e:
            raise translate(e, backend=self.label) from e
        return conn

    async def _disconnect(self, conn: psycopg.AsyncConnection[Any]) -> None:
        await conn.close()

    async def _check_server(self, conn: psycopg.AsyncConnection[Any]) -> None:
        version = conn.info.server_version
        if version < _MIN_SERVER:
            raise ConfigError(
                f"NOTESMCP_DATABASE_URL names a Postgres {version // 10000} server; "
                "NotesMCP needs Postgres 16 or newer"
            )

    async def _try_lock(self, conn: psycopg.AsyncConnection[Any], key: int) -> bool:
        rows = await self._fetch(conn, "SELECT pg_try_advisory_lock(?)", (key,), one=True)
        return bool(rows and rows[0][0])

    async def _unlock(self, conn: psycopg.AsyncConnection[Any], key: int) -> None:
        await self._run(conn, "SELECT pg_advisory_unlock(?)", (key,))

    async def _take_server_lock(self, conn: psycopg.AsyncConnection[Any]) -> None:
        if not await self._try_lock(conn, _SERVER_LOCK):
            raise ConfigError(
                f"{_HELD_ELSEWHERE}; stop that server, or point this one at its own database"
            )

    async def _claim_database(self, conn: psycopg.AsyncConnection[Any]) -> None:
        """Take the server lock; with a handoff wait, ask its holder to hand it over first."""
        if not self._handoff_wait_s:
            await self._take_server_lock(conn)
            return
        if await self._try_lock(conn, _SERVER_LOCK):
            return
        if not await self._try_lock(conn, _HANDOFF_LOCK):
            raise ConfigError(
                f"{_HELD_ELSEWHERE}, and another server is already waiting to take it over"
            )
        logger.info("postgres_handoff_requested", extra={"wait_s": self._handoff_wait_s})
        try:
            deadline = time.monotonic() + self._handoff_wait_s
            while time.monotonic() < deadline:
                await asyncio.sleep(_HANDOFF_POLL_S)
                if await self._try_lock(conn, _SERVER_LOCK):
                    logger.info("postgres_handoff_received")
                    return
        finally:
            # Taken or not, stop asking; a connection that broke has already let it go.
            if not (conn.closed or conn.broken):
                await self._unlock(conn, _HANDOFF_LOCK)
        raise ConfigError(
            f"{_HELD_ELSEWHERE}, and it did not hand it over within {self._handoff_wait_s} s: "
            "it may run a NotesMCP without handoff, or without NOTESMCP_DATABASE_HANDOFF_WAIT_S"
        )

    async def _watch_for_replacement(self) -> None:
        """Hand the database over when a server asks for it; say so if that one leaves."""
        while True:
            await asyncio.sleep(_HANDOFF_POLL_S)
            try:
                await self._handoff_step()
            except NotesMCPError:
                # The database could not be reached; the next poll tries again, and writes in
                # between report the same failure to their callers.
                logger.warning("postgres_handoff_check_failed", exc_info=True)

    async def _handoff_step(self) -> None:
        try:
            if self._handed_over:
                await self._notice_if_abandoned()
            elif await self._replacement_waiting():
                await self._hand_over()
        finally:
            self.handoff_checks += 1

    async def _standby_writer(self) -> psycopg.AsyncConnection[Any] | None:
        """The writer for a handoff check, called under the write lock; None to skip this poll."""
        writer = self._writer
        if writer is None:
            return None
        if writer.closed or writer.broken:
            if not self._handed_over:
                return None  # the next block reconnects and takes the lock back
            # A standby whose connection dropped: reconnect so it can still notice its
            # replacement leaving; it holds no lock.
            await self._disconnect(writer)
            self._writer = writer = await self._connect()
        return writer

    async def _waiter_present(self, conn: psycopg.AsyncConnection[Any]) -> bool:
        return await self._lock_held(conn, _HANDOFF_LOCK)

    async def _lock_held(self, conn: psycopg.AsyncConnection[Any], key: int) -> bool:
        """Whether any session holds the advisory lock ``key`` on this database."""
        high, low = (key >> 32) & 0xFFFFFFFF, key & 0xFFFFFFFF
        rows = await self._fetch(conn, _WAITER_SQL, (high, low), one=True)
        return bool(rows and rows[0][0])

    async def _replacement_waiting(self) -> bool:
        async with self._tx_lock:
            writer = await self._standby_writer()
            if writer is None:
                return False
            return await self._waiter_present(writer)

    async def _hand_over(self) -> None:
        """Refuse new provider writes, let the running ones finish and record, then let go."""
        self._stepping_down = True
        try:
            try:
                async with asyncio.timeout(_DRAIN_S):
                    await self._drained.wait()
            except TimeoutError:
                # Letting go now would leave a provider changed without its record: keep the
                # database; the replacement gives up when its own wait ends.
                logger.warning(
                    "postgres_handoff_refused_writes_still_running",
                    extra={"count": self._in_flight},
                )
                return
            # Under the write lock, so the server lock is never released in the middle of a block.
            async with self._tx_lock:
                writer = await self._standby_writer()
                if writer is None:
                    return
                if not await self._waiter_present(writer):
                    return  # the replacement stopped waiting: keep serving
                try:
                    await self._unlock(writer, _SERVER_LOCK)
                except BaseException:
                    # Whether the lock went is unknown. Closing the connection ends its session
                    # and any lock it still held; this server steps down all the same, so it
                    # never serves as owner again (the standby reconnects without the lock).
                    logger.warning("postgres_handoff_unlock_interrupted", exc_info=True)
                    with contextlib.suppress(Exception):
                        await self._disconnect(writer)
                    raise
                finally:
                    self._handed_over = True
                    self._epoch += 1
                logger.warning("postgres_handed_over")
        finally:
            self._stepping_down = False

    async def _notice_if_abandoned(self) -> None:
        """After the handover: when nobody holds the server lock or waits for it, the replacement
        left without the database. This server does not take it back (what it holds in memory may
        be stale); it asks to be restarted. The lock is only looked at, never taken."""
        if self._abandoned.is_set():
            return
        async with self._tx_lock:
            writer = await self._standby_writer()
            if writer is None:
                return
            if await self._waiter_present(writer) or await self._lock_held(writer, _SERVER_LOCK):
                return
            logger.error("postgres_replacement_left_without_the_database")
            self._abandoned.set()

    async def _create_schema(self, conn: psycopg.AsyncConnection[Any]) -> None:
        try:
            await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        except psycopg.errors.InsufficientPrivilege as e:
            raise ConfigError(
                f"the NOTESMCP_DATABASE_URL user cannot create the schema {SCHEMA!r}; "
                f"create it once (CREATE SCHEMA {SCHEMA} AUTHORIZATION <user>) or grant CREATE "
                "on the database"
            ) from e

    async def _refuse_newer_schema(self, conn: psycopg.AsyncConnection[Any]) -> None:
        if self._schema_ceiling is None:
            return
        # Through _fetch, so a failure reads like any other statement's.
        found = await self._fetch(
            conn, f"SELECT to_regclass('{SCHEMA}._schema_version') AS t", (), one=True
        )
        if not found or found[0]["t"] is None:
            return  # a new database
        top = await self._fetch(
            conn, f"SELECT MAX(version) AS v FROM {SCHEMA}._schema_version", (), one=True
        )
        highest = int(top[0]["v"]) if top and top[0]["v"] is not None else 0
        if highest > self._schema_ceiling:
            raise newer_schema_error(highest, self._schema_ceiling)

    async def _install_functions(self, conn: psycopg.AsyncConnection[Any]) -> None:
        sql = resources.files(__package__).joinpath("functions.sql").read_text(encoding="utf-8")
        await self._run(conn, sql, ())

    # --- connections -------------------------------------------------------------------------

    async def _writer_ready(self) -> psycopg.AsyncConnection[Any]:
        """The writer, replaced (and its server lock taken again) if the server dropped it.

        A replacement that cannot take the lock back is closed, never kept: the next block tries
        again instead of writing on a connection that does not hold the database.
        """
        writer = self._writer
        if writer is None:
            raise AdapterError(backend=self.label, message=self._not_open_message)
        self.ensure_accepts_writes()
        idle = time.monotonic() - self._writer_used
        stale = idle > CHECK_AFTER_S and not await is_alive(writer)
        if writer.closed or writer.broken or stale:
            logger.warning("postgres_writer_reconnect", extra={"idle_s": round(idle)})
            await self._disconnect(writer)
            replacement = await self._connect()
            try:
                await self._take_server_lock(replacement)
            except BaseException:
                await self._disconnect(replacement)
                raise
            self._writer = writer = replacement
        self._writer_used = time.monotonic()
        return writer

    def mark_idle_for_test(self) -> None:
        """Make the next block check its writer, as after a long idle spell."""
        self._writer_used = 0.0

    def _lends_readers(self) -> bool:
        return self._pool is not None

    def _lend_reader(self) -> AbstractAsyncContextManager[psycopg.AsyncConnection[Any]]:
        if self._pool is None:
            raise AdapterError(backend=self.label, message=self._not_open_message)
        return self._pool.connection()

    def _conn_in_transaction(self, conn: psycopg.AsyncConnection[Any]) -> bool:
        return conn.info.transaction_status in (
            TransactionStatus.INTRANS,
            TransactionStatus.INERROR,
        )

    # --- statements --------------------------------------------------------------------------

    async def _run(self, conn: psycopg.AsyncConnection[Any], sql: str, params: Params) -> int:
        query, args = _statement(sql, params)
        try:
            cur = await conn.execute(query, args)
        except psycopg.Error as e:
            raise translate(e, backend=self.label) from e
        return cur.rowcount

    async def _run_many(
        self, conn: psycopg.AsyncConnection[Any], sql: str, rows: Iterable[Params]
    ) -> int:
        try:
            async with conn.cursor() as cur:
                await cur.executemany(to_pyformat(sql), list(rows))
                return cur.rowcount
        except psycopg.Error as e:
            raise translate(e, backend=self.label) from e

    @asynccontextmanager
    async def _query(
        self, conn: psycopg.AsyncConnection[Any], sql: str, params: Params
    ) -> AsyncIterator[Cursor]:
        query, args = _statement(sql, params)
        cur = conn.cursor()
        try:
            try:
                await cur.execute(query, args)
            except psycopg.Error as e:
                raise translate(e, backend=self.label) from e
            yield _PgCursor(cur, self.label)
        finally:
            await cur.close()

    async def _fetch(
        self, conn: psycopg.AsyncConnection[Any], sql: str, params: Params, *, one: bool
    ) -> list[Row]:
        async with self._query(conn, sql, params) as cur:
            if one:
                row = await cur.fetchone()
                return [] if row is None else [row]
            return await cur.fetchall()

    async def _iterate(
        self, conn: psycopg.AsyncConnection[Any], sql: str, params: Params
    ) -> AsyncIterator[Row]:
        # A server-side cursor, so a large table arrives a page at a time; it lives only
        # inside a transaction, so an idle connection gets one for the read.
        if conn.info.transaction_status is TransactionStatus.IDLE:
            async with conn.transaction():
                async for row in self._server_rows(conn, sql, params):
                    yield row
        else:
            async for row in self._server_rows(conn, sql, params):
                yield row

    async def _server_rows(
        self, conn: psycopg.AsyncConnection[Any], sql: str, params: Params
    ) -> AsyncIterator[Row]:
        query, args = _statement(sql, params)
        cur = conn.cursor(name=f"notesmcp_stream_{next(_stream_ids)}")
        cur.itersize = _STREAM_PAGE_ROWS
        try:
            try:
                await cur.execute(query, args)
            except psycopg.Error as e:
                raise translate(e, backend=self.label) from e
            async for row in _PgCursor(cur, self.label):
                yield row
        finally:
            await cur.close()

    def _split_script(self, sql: str) -> list[str]:
        # Postgres runs a whole script in one simple-protocol call.
        return [sql]

    # --- copies ------------------------------------------------------------------------------

    @asynccontextmanager
    async def read_snapshot(self) -> AsyncIterator[Database]:
        """A read-only view frozen at one moment: a REPEATABLE READ transaction on a reader."""
        async with self._lend_reader() as conn:
            await self._run(conn, "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY", ())
            view = _Pinned(self, conn)
            try:
                # Postgres takes the snapshot at the first query, not at BEGIN: take it now.
                await self._run(conn, "SELECT 1", ())
                yield view
            finally:
                view._shared = None
                await self._run(conn, "ROLLBACK", ())

    async def backup_to(self, dest: Path) -> None:
        raise ValidationError(
            field="backup",
            reason="a Postgres database is backed up by its host (pg_dump or the provider's "
            "snapshots); notesmcp --backup copies a SQLite file only",
        )

    @asynccontextmanager
    async def migration_block(self, *, rebuild: bool) -> AsyncIterator[Self]:
        # Postgres changes constraints in place, so a rebuild needs nothing more; a large
        # table rewrite must not hit the connection's 30 s statement limit.
        async with self.transaction():
            await self.execute("SET LOCAL statement_timeout = 0")
            yield self

    async def backup_before_migrate(self, target_version: int) -> str | None:
        # The host keeps the copies (snapshots, point-in-time restore); there is no file to copy.
        logger.info(
            "postgres_migrate_without_copy",
            extra={"target_version": target_version, "safety_net": "provider backups or pg_dump"},
        )
        return None


class _Pinned(PostgresDatabase):
    """One borrowed connection inside a snapshot transaction; it opens and closes nothing."""

    def __init__(self, source: PostgresDatabase, conn: psycopg.AsyncConnection[Any]) -> None:
        super().__init__(source._dsn, label=source.label)
        self._shared = conn

    async def open(self) -> None:
        raise AdapterError(backend=self.label, message="a snapshot view cannot be reopened")

    async def close(self) -> None:
        return None

    @property
    def is_open(self) -> bool:
        return self._shared is not None

    def _lends_readers(self) -> bool:
        return False


__all__ = ["PgRow", "PostgresDatabase"]
