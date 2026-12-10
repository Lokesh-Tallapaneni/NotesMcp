"""aiosqlite open/close/migrate/list_schema_versions/transaction base under ``UnifiedCache``.

Subclasses declare two ClassVars:
- `_BACKEND`: backend name surfaced in `AdapterError`.
- `_MIGRATIONS_DIR`: directory whose `NNNN_*.sql` files are applied in order.

Subclasses that need per-version SQL massaging override `_run_migration_sql`
(see `UnifiedCache` for the version-2 BLOCK splitter).

Every public coroutine method of a subclass reports a `sqlite3.OperationalError` (a locked
database, a missing table) as `AdapterError`, except inside a `transaction()` block, whose caller
gets the raw connection and its raw errors.

Outside a block, each public read runs on a reader connection of its own (a small pool), so
another request's cursor that is still fetching can never pin the snapshot it reads: a row
committed a moment ago is always seen.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import logging
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, cast

import aiosqlite

from notesmcp.adapters._migrations import pending_migrations
from notesmcp.core.errors import AdapterError, ConflictError, ValidationError

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

# Pre-migration safety copies kept next to the database; older ones are removed.
_KEEP_PRE_MIGRATE_BACKUPS = 3

# Reader connections for a file database; more concurrent reads wait for a free one.
_READER_CONNECTIONS = 4

# Set by ``cache._protocols.writes``: such a method runs on the writer, never on a reader.
RUNS_IN_TRANSACTION = "_notesmcp_runs_in_transaction"


class TransactionBlock:
    """One open ``transaction()`` block: its connection and the callbacks to run after COMMIT."""

    __slots__ = ("_on_commit", "conn", "ended", "owner")

    def __init__(self, owner: object, conn: aiosqlite.Connection) -> None:
        self.owner = owner
        self.conn = conn
        self.ended = False
        self._on_commit: list[Callable[[], object]] = []

    def on_commit(self, callback: Callable[[], object]) -> None:
        """Run ``callback`` once the block has committed; it is dropped if the block rolls back."""
        self._on_commit.append(callback)

    def callback_mark(self) -> int:
        return len(self._on_commit)

    def drop_callbacks_after(self, mark: int) -> None:
        del self._on_commit[mark:]

    def run_commit_callbacks(self) -> list[Awaitable[object]]:
        """Run each callback; the awaitables the async ones return, for the block to await."""
        callbacks, self._on_commit = self._on_commit, []
        pending: list[Awaitable[object]] = []
        for callback in callbacks:
            result = callback()
            if inspect.isawaitable(result):
                pending.append(result)
        return pending


_active_transaction: ContextVar[TransactionBlock | None] = ContextVar(
    "notesmcp_sqlite_transaction", default=None
)


class _ReaderPool:
    """Reader connections lent out one per top-level read and handed back when it ends."""

    def __init__(self, conns: list[aiosqlite.Connection]) -> None:
        self._all = conns
        self._idle: asyncio.Queue[aiosqlite.Connection] = asyncio.Queue()
        for conn in conns:
            self._idle.put_nowait(conn)

    @asynccontextmanager
    async def lend(self) -> AsyncIterator[aiosqlite.Connection]:
        conn = await self._idle.get()
        try:
            yield conn
        finally:
            self._idle.put_nowait(conn)

    async def close(self) -> None:
        for conn in self._all:
            await conn.close()


# The reader lent to the current task's read, with the cache that lent it.
_active_reader: ContextVar[tuple[object, aiosqlite.Connection] | None] = ContextVar(
    "notesmcp_sqlite_reader", default=None
)

_TRANSLATED = "_notesmcp_translates_operational_errors"


def _operational_errors_as_adapter_errors(
    method: Callable[..., Awaitable[Any]],
) -> Callable[..., Awaitable[Any]]:
    on_writer = bool(getattr(method, RUNS_IN_TRANSACTION, False))

    @functools.wraps(method)
    async def translated(self: SqliteCacheBase, *args: Any, **kwargs: Any) -> Any:
        try:
            if on_writer:
                return await method(self, *args, **kwargs)
            async with self._own_reader():
                return await method(self, *args, **kwargs)
        except sqlite3.OperationalError as e:
            # Inside transaction() the caller owns the raw connection and its errors.
            if self._current_transaction() is not None:
                raise
            raise AdapterError(backend=self._BACKEND, message=f"{method.__name__}: {e}") from e
        except sqlite3.IntegrityError as e:
            if self._current_transaction() is not None:
                raise
            raise ConflictError(f"{method.__name__}: {e}") from e

    setattr(translated, _TRANSLATED, True)
    return translated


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


def _split_statements(sql: str) -> list[str]:
    """Split a script into statements; a trigger body with inner semicolons stays whole."""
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


class SqliteCacheBase(CacheHost):
    """Shared async aiosqlite lifecycle plus per-backend filtered reads and deps."""

    _BACKEND: ClassVar[str] = "sqlite_cache"
    _MIGRATIONS_DIR: ClassVar[Path] = Path()
    _NOT_OPEN_MESSAGE: ClassVar[str] = "cache not opened"

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for name in dir(cls):
            if name.startswith("_"):
                continue
            method = inspect.getattr_static(cls, name)
            if inspect.iscoroutinefunction(method) and not getattr(method, _TRANSLATED, False):
                setattr(cls, name, _operational_errors_as_adapter_errors(method))

    def __init__(
        self, *, path: Path, keep_migration_backups: int = _KEEP_PRE_MIGRATE_BACKUPS
    ) -> None:
        self._path = path
        self._keep_migration_backups = keep_migration_backups
        self._conn: aiosqlite.Connection | None = None
        self._writer: aiosqlite.Connection | None = None
        self._readers: _ReaderPool | None = None
        self._tx_lock = asyncio.Lock()
        # The cache that owns the connections; a narrowed copy shares it, so its writes join
        # the original's open block and its reads the reader that block's task borrowed.
        self._root: SqliteCacheBase = self

    async def open(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await self._open_connection()
        if str(self._path) != ":memory:":
            self._writer = await self._open_connection()
            self._readers = _ReaderPool(
                [await self._open_connection() for _ in range(_READER_CONNECTIONS)]
            )

    async def _open_connection(self) -> aiosqlite.Connection:
        conn = await aiosqlite.connect(self._path, isolation_level=None)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute("PRAGMA synchronous=NORMAL")
        # Writers back off up to 5 s on a locked DB instead of failing with
        # SQLITE_BUSY immediately — the web app, background sync, and MCP
        # callers all write to the same file concurrently.
        await conn.execute("PRAGMA busy_timeout=5000")
        await self._prepare_connection(conn)
        return conn

    async def _prepare_connection(self, conn: aiosqlite.Connection) -> None:
        """Hook for per-connection setup such as registering SQL functions."""

    @asynccontextmanager
    async def transaction(self, *, commit: bool = True) -> AsyncIterator[aiosqlite.Connection]:
        """Run several statements atomically: all land or none do (``commit=False``: none).

        A file database runs every block on one long-lived writer connection, which this cache's
        methods pick up for the code inside the block, so writes from other tasks never join the
        transaction and are never undone by its rollback. A task started inside the block must not
        outlive it: once the block ends it falls back to the shared connection. Callbacks given to
        ``on_commit`` of the active block run after COMMIT and never after a rollback.
        ``:memory:`` has one connection only, so it does not isolate other tasks' writes.

        A block opened inside another in the same task is a SAVEPOINT of the outer one: its
        rollback undoes only its own statements, and nothing lands before the outer COMMIT.
        """
        outer = self._current_transaction()
        if outer is not None:
            async with self._savepoint(outer, commit=commit) as conn:
                yield conn
            return
        async with self._tx_lock:
            conn = self._writer or self._require_conn()
            block = TransactionBlock(self._root, conn)
            token = _active_transaction.set(block)
            try:
                try:
                    await self._run_to_completion(conn, "BEGIN IMMEDIATE")
                    yield conn
                except BaseException:
                    if conn.in_transaction:
                        await self._run_to_completion(conn, "ROLLBACK")
                    raise
                await self._run_to_completion(conn, "COMMIT" if commit else "ROLLBACK")
            finally:
                block.ended = True
                _active_transaction.reset(token)
            announced = block.run_commit_callbacks() if commit else []
        # Outside the lock, so a callback may write in its own transaction.
        for pending in announced:
            await pending

    @asynccontextmanager
    async def _savepoint(
        self, block: TransactionBlock, *, commit: bool
    ) -> AsyncIterator[aiosqlite.Connection]:
        conn = block.conn
        mark = block.callback_mark()
        await self._run_to_completion(conn, "SAVEPOINT nested")
        try:
            yield conn
        except BaseException:
            await self._run_to_completion(conn, "ROLLBACK TO nested")
            await self._run_to_completion(conn, "RELEASE nested")
            block.drop_callbacks_after(mark)
            raise
        if not commit:
            await self._run_to_completion(conn, "ROLLBACK TO nested")
            block.drop_callbacks_after(mark)
        await self._run_to_completion(conn, "RELEASE nested")

    @staticmethod
    async def _run_to_completion(conn: aiosqlite.Connection, statement: str) -> None:
        # The statement runs on aiosqlite's thread even if we are cancelled; wait for it so the
        # long-lived writer is never left inside a transaction nobody will end.
        step = asyncio.ensure_future(conn.execute(statement))
        try:
            await asyncio.shield(step)
        except asyncio.CancelledError:
            await step
            raise

    async def batch(self, fn: Callable[[sqlite3.Connection], _T]) -> _T:
        """Run ``fn`` on the database thread with the connection this cache would use now.

        Several statements cost one thread hand-off instead of one each. Inside a
        ``transaction()`` block ``fn`` runs in that block; outside one it runs on the shared
        connection in autocommit, so a batch that writes belongs inside a block (``@writes``).
        """
        conn = self._require_conn()
        # aiosqlite has no public run-on-thread call; its internals are pinned in pyproject and
        # checked by tests/adapters/test_sqlite_batch.py.
        return cast(_T, await conn._execute(lambda: fn(conn._conn)))  # type: ignore[no-untyped-call]

    async def defer_until_commit(self, callback: Callable[[], Awaitable[object] | object]) -> None:
        """Run ``callback`` now, or after the open ``transaction()`` commits (never on rollback).

        For a signal others act on by reading the rows it announces (a wake-up, a live event).
        """
        block = self._current_transaction()
        if block is not None:
            block.on_commit(callback)
            return
        result = callback()
        if inspect.isawaitable(result):
            await result

    def _current_transaction(self) -> TransactionBlock | None:
        """The live ``transaction()`` block of this cache in the current task, if any."""
        block = _active_transaction.get()
        if block is None or block.owner is not self._root or block.ended:
            return None
        return block

    async def close(self) -> None:
        if self._readers is not None:
            await self._readers.close()
            self._readers = None
        if self._writer is not None:
            await self._writer.close()
            self._writer = None
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def migrate(self) -> None:
        conn = self._require_conn()
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS _schema_version "
            "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        async with conn.execute("SELECT version FROM _schema_version") as cur:
            applied = {row[0] async for row in cur}
        pending = pending_migrations(self._MIGRATIONS_DIR, applied)
        backup = None
        if pending and applied:
            backup = await self._backup_before_migrate(pending[-1][0])
        for version, migration in pending:
            sql = migration.read_text(encoding="utf-8")
            # The script and its version row land together or not at all.
            await conn.execute("BEGIN IMMEDIATE")
            try:
                await self._run_migration_sql(version, sql)
                await conn.execute(
                    "INSERT INTO _schema_version(version, applied_at) VALUES (?, ?)",
                    (version, datetime.now(UTC).isoformat()),
                )
            except BaseException as e:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK")
                if isinstance(e, sqlite3.Error):
                    kept = f". Your data from before the upgrade is in {backup}" if backup else ""
                    raise AdapterError(
                        backend=self._BACKEND, message=f"migration {version} failed: {e}{kept}"
                    ) from e
                raise
            await conn.execute("COMMIT")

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
        conn = self._require_conn()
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

    async def _backup_before_migrate(self, target_version: int) -> Path | None:
        """Copy an existing database aside before upgrading its schema; keep the newest few."""
        if str(self._path) == ":memory:":
            return None
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        dest = Path(f"{self._path}.pre-migrate-v{target_version}-{stamp}.bak")
        await self.backup_to(dest)
        logger.info("pre_migrate_backup", extra={"path": str(dest), "target": target_version})
        # Newest last by the timestamp in the name; "v10" would sort before "v9" by name alone.
        old = sorted(
            self._path.parent.glob(f"{self._path.name}.pre-migrate-*.bak"),
            key=lambda p: p.name.removesuffix(".bak").rsplit("-", 1)[-1],
        )
        for stale in old[: -self._keep_migration_backups]:
            stale.unlink(missing_ok=True)
        return dest

    async def _run_migration_sql(self, version: int, sql: str) -> None:
        """Apply one migration file's SQL inside the caller's transaction.

        ``executescript`` would commit first, so statements run one by one; a script's own
        BEGIN/COMMIT is dropped. Override to special-case a version.
        """
        conn = self._require_conn()
        for statement in _split_statements(sql):
            await conn.execute(statement)

    async def list_schema_versions(self) -> list[int]:
        conn = self._require_conn()
        async with conn.execute("SELECT version FROM _schema_version ORDER BY version") as cur:
            return [row[0] async for row in cur]

    @asynccontextmanager
    async def _own_reader(self) -> AsyncIterator[None]:
        """Lend this task's read a reader of its own, unless it is in a block or has one."""
        lent = _active_reader.get()
        if (
            self._readers is None
            or self._current_transaction() is not None
            or (lent is not None and lent[0] is self._root)
        ):
            yield
            return
        async with self._readers.lend() as conn:
            token = _active_reader.set((self._root, conn))
            try:
                yield
            finally:
                _active_reader.reset(token)

    def _require_conn(self) -> aiosqlite.Connection:
        block = self._current_transaction()
        if block is not None:
            return block.conn
        lent = _active_reader.get()
        if lent is not None and lent[0] is self._root and self._readers is not None:
            return lent[1]
        if self._conn is None:
            raise AdapterError(backend=self._BACKEND, message=self._NOT_OPEN_MESSAGE)
        return self._conn


__all__ = ["SqliteCacheBase", "TransactionBlock"]
