"""The cache's lifecycle, blocks and migrations over one ``Database`` (any backend).

Subclasses declare ``_BACKEND`` (the name an ``AdapterError`` carries) and ``_MIGRATIONS_DIR``
(``NNNN_*.sql`` files applied in order), and may override ``_run_migration_sql`` to special-case
a version.

Outside a block, each public read runs on a reader connection of its own, so another request's
cursor that is still fetching can never pin the snapshot it reads.
"""

from __future__ import annotations

import functools
import inspect
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, cast

from notesmcp.core.errors import AdapterError, ConfigError, NotesMCPError
from notesmcp.storage.console import SqlConsole
from notesmcp.storage.contract import Backend, Database
from notesmcp.storage.migrations import (
    REBUILD_MARK,
    baseline_migration,
    newer_schema_error,
    newest_known,
    pending_migrations,
)

T = TypeVar("T")

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
    from notesmcp.core.fence import Fence
else:
    CacheHost = object

# Set by ``cache._protocols.writes``: such a method runs on the writer, never on a reader.
RUNS_IN_TRANSACTION = "_notesmcp_runs_in_transaction"
_LENDS_READER = "_notesmcp_lends_reader"


def _on_a_reader(method: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    """Run a public read on a reader of its own; a write method runs on the writer."""
    if getattr(method, RUNS_IN_TRANSACTION, False):
        return method

    @functools.wraps(method)
    async def lent(self: CacheBase, *args: Any, **kwargs: Any) -> Any:
        async with self._db.reading():
            return await method(self, *args, **kwargs)

    setattr(lent, _LENDS_READER, True)
    return lent


class CacheRepository(CacheHost):
    """One domain's queries over the shared ``Database``: each public read on a reader of its
    own, each write in a block on the writer; the mixins add the queries."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for name in dir(cls):
            if name.startswith("_"):
                continue
            method = inspect.getattr_static(cls, name)
            if inspect.iscoroutinefunction(method) and not getattr(method, _LENDS_READER, False):
                setattr(cls, name, _on_a_reader(method))

    def __init__(self, *, database: Database) -> None:
        self._db = database
        self._fence: Fence | None = None

    @asynccontextmanager
    async def transaction(self, *, commit: bool = True) -> AsyncIterator[Database]:
        """Run several statements atomically: all land or none do (``commit=False``: none).

        One writer behind a lock, so other tasks' writes never join the block; a block inside
        another in the same task is a savepoint of it.
        """
        async with self._db.transaction(commit=commit) as db:
            yield db

    async def defer_until_commit(self, callback: Callable[[], Awaitable[object] | object]) -> None:
        """Run ``callback`` now, or after the open ``transaction()`` commits (never on rollback).

        For a signal others act on by reading the rows it announces (a wake-up, a live event).
        """
        await self._db.defer_until_commit(callback)


class CacheBase(CacheRepository):
    """Open, close and schema migrations over the database the repositories share."""

    _BACKEND: ClassVar[str] = "cache"
    _MIGRATIONS_DIR: ClassVar[Path] = Path()
    _POSTGRES_MIGRATIONS_DIR: ClassVar[Path | None] = None

    def __init__(self, *, database: Database) -> None:
        super().__init__(database=database)
        # A narrowed copy shares the database, so its writes join the original's open block
        # and its reads the reader that block's task borrowed.
        self._root: CacheBase = self

    async def open(self) -> None:
        self._db.expect_schema_at_most(newest_known(self._migrations_dir()))
        await self._db.open()

    async def close(self) -> None:
        await self._db.close()

    def _require_conn(self) -> Any:
        """Raw SQL for tests, never used in src: SQLite's own connection in use now (its trace
        callback and all), else a console over the database speaking the same ``?`` dialect."""
        if self._db.backend is Backend.SQLITE:
            return cast(Any, self._db).connection()
        return SqlConsole(self._db)

    def claim_background_work(self) -> bool:
        """Whether this process runs the timed syncs and jobs for the database (one does)."""
        return self._db.claim_background_work()

    def is_writable(self) -> bool:
        """Whether this server may change the database (False once it handed it over)."""
        return self._db.is_writable()

    def ensure_accepts_writes(self) -> None:
        """Raise ``DatabaseBusyError`` while this server must change nothing (a handoff)."""
        self._db.ensure_accepts_writes()

    def claim_write(self) -> AbstractAsyncContextManager[None]:
        """Around a provider write and its record, which a database handoff waits for."""
        return self._db.claim_write()

    def get_ownership_epoch(self) -> int:
        """Changes when this server hands its database over (stale caches)."""
        return self._db.get_ownership_epoch()

    async def wait_until_abandoned(self) -> None:
        """Return once the replacement this server handed its database to left without it."""
        await self._db.wait_until_abandoned()

    def claim_write_for(self, work: Awaitable[T]) -> Awaitable[T]:
        """A follow-up a write starts, counted as a write until it ends (a handoff waits)."""
        return self._db.claim_write_for(work)

    async def backup_to(self, dest: Path) -> None:
        """Write a consistent online copy of the database to ``dest`` (never overwrites)."""
        await self._db.backup_to(dest)

    async def migrate(self) -> None:
        db = self._db
        await db.execute(
            "CREATE TABLE IF NOT EXISTS _schema_version "
            "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {int(r[0]) for r in await db.fetch_all("SELECT version FROM _schema_version")}
        directory = self._migrations_dir()
        if not applied:
            applied = await self._apply_baseline(directory)
        pending = pending_migrations(directory, applied)
        known = newest_known(directory)
        backup = None
        if pending and applied:
            backup = await db.backup_before_migrate(pending[-1][0])
        for version, migration in pending:
            sql = migration.read_text(encoding="utf-8")
            try:
                # The script and its version row land together or not at all.
                async with db.migration_block(rebuild=REBUILD_MARK.search(sql) is not None):
                    # Another process on the same SQLite file may have applied it while this one
                    # waited for the write lock; ``pending`` was read before that lock.
                    # A newer NotesMCP may have upgraded past this binary meanwhile: refused
                    # first, before a version it applied is skipped as done.
                    top = await db.fetch_one("SELECT MAX(version) FROM _schema_version")
                    if top is not None and top[0] is not None and int(top[0]) > known:
                        raise newer_schema_error(int(top[0]), known)
                    if await db.fetch_one(
                        "SELECT 1 FROM _schema_version WHERE version = ?", (version,)
                    ):
                        continue
                    await self._run_migration_sql(version, sql)
                    await db.execute(
                        "INSERT INTO _schema_version (version, applied_at) VALUES (?, ?)",
                        (version, datetime.now(UTC).isoformat()),
                    )
            except ConfigError:
                raise  # the refusal of a newer database, as it is: no migration failed
            except NotesMCPError as e:
                kept = f". Your data from before the upgrade is in {backup}" if backup else ""
                reason = (
                    e.driver_detail or str(e).removeprefix(f"[{e.backend}] ")
                    if isinstance(e, AdapterError)
                    else e
                )
                raise AdapterError(
                    backend=self._BACKEND, message=f"migration {version} failed: {reason}{kept}"
                ) from e

    def _migrations_dir(self) -> Path:
        if self._db.backend is Backend.SQLITE:
            return self._MIGRATIONS_DIR
        if self._POSTGRES_MIGRATIONS_DIR is None:
            raise ConfigError(f"{self._BACKEND} has no schema for a {self._db.backend} database")
        return self._POSTGRES_MIGRATIONS_DIR

    async def _apply_baseline(self, directory: Path) -> set[int]:
        """On an empty database, run the baseline and mark every version up to it as applied."""
        baseline = baseline_migration(directory)
        if baseline is None:
            return set()
        version, path = baseline
        now = datetime.now(UTC).isoformat()
        try:
            async with self._db.transaction():
                await self._db.run_script(path.read_text(encoding="utf-8"))
                await self._db.executemany(
                    "INSERT INTO _schema_version (version, applied_at) VALUES (?, ?)",
                    [(v, now) for v in range(1, version + 1)],
                )
        except NotesMCPError as e:
            raise AdapterError(
                backend=self._BACKEND, message=f"the {path.name} schema failed: {e}"
            ) from e
        logger.info("schema_baseline_applied", extra={"version": version})
        return set(range(1, version + 1))

    async def _run_migration_sql(self, version: int, sql: str) -> None:
        """Apply one migration file's SQL inside the caller's block."""
        await self._db.run_script(sql)

    async def list_schema_versions(self) -> list[int]:
        rows = await self._db.fetch_all("SELECT version FROM _schema_version ORDER BY version")
        return [int(r[0]) for r in rows]


__all__ = ["RUNS_IN_TRANSACTION", "CacheBase"]
