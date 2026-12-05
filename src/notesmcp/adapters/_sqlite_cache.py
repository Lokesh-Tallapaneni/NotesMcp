"""Shared aiosqlite open/close/migrate/schema_versions base for adapter caches.

Every per-backend `_Cache` and the unified cache duplicate the same PRAGMA setup,
`_schema_version` table creation, migration runner, and `sqlite3.Error → AdapterError`
translation. This base centralizes that boilerplate so PRAGMA changes or migration
bug fixes land once.

Subclasses declare two ClassVars:
- `_BACKEND`: backend name surfaced in `AdapterError`.
- `_MIGRATIONS_DIR`: directory whose `NNNN_*.sql` files are applied in order.

Subclasses that need per-version SQL massaging override `_run_migration_sql`
(see `UnifiedCache` for the version-2 BLOCK splitter).

Subclasses that share the per-backend items/projects/deps/FTS schema (azure,
github, notion, todoist, blob) inherit from `PerBackendSqliteCache` (declared
below) instead. It adds the shared `find_item_rows`, `search_item_rows`,
`has_dep_cycle`, `add_dependency`, `remove_dependency`, `list_blockers`,
`list_blocked_by`, and `has_project_ancestor_cycle` on top, parameterized by
`_TABLE_PREFIX` / `_DEPS_TABLE` / `_FTS_TABLE` / `_PROJECTS_TABLE`. The
done-column dialect (boolean column vs `state='closed'`) is selected by
overriding `_done_predicate` and `_ready_blocker_predicate`.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar

import aiosqlite

from notesmcp.adapters._migrations import pending_migrations
from notesmcp.core.errors import AdapterError, ConflictError, NotFoundError
from notesmcp.core.ids import TagId
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, Order, OrderBy

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

logger = logging.getLogger(__name__)

# Pre-migration safety copies kept next to the database; older ones are removed.
_KEEP_PRE_MIGRATE_BACKUPS = 3

F = TypeVar("F", bound=Callable[..., Awaitable[Any]])


def integrity_to_conflict(method: F) -> F:
    """Translate `sqlite3.IntegrityError` at an adapter write into `ConflictError`.

    Apply to any cache method that writes rows the domain sees. The decorator
    fails closed: an unguarded write is visible in review as a missing
    `@integrity_to_conflict` on a method that plainly writes, rather than an
    absent entry in a hand-maintained tuple three files away
    (see F1 in docs/refactor-design.md).

    Do NOT stack on methods that already dispatch IntegrityError into a more
    specific subclass (e.g. `NotFoundError` on FK violation) — those keep
    their bespoke `except sqlite3.IntegrityError` for the disambiguation.
    """

    @wraps(method)
    async def wrapper(self: PerBackendSqliteCache, *args: Any, **kwargs: Any) -> Any:
        try:
            return await method(self, *args, **kwargs)
        except sqlite3.IntegrityError as e:
            entity = method.__name__.removeprefix("upsert_").removeprefix("create_")
            raise ConflictError(f"{self._BACKEND} {entity} cache write failed: {e}") from e

    wrapper._integrity_wrapped = True  # type: ignore[attr-defined]
    return wrapper  # type: ignore[return-value]


def _wrap_integrity_to_conflict(
    method: Callable[..., Awaitable[None]], name: str
) -> Callable[..., Awaitable[None]]:
    """Legacy wrapper kept for the __init_subclass__ upsert auto-decoration path.

    F1 introduces the explicit `@integrity_to_conflict` decorator as the
    preferred mechanism. This variant stays until `_INTEGRITY_WRAPPED_UPSERTS`
    is retired at every backend (call sites must switch to the decorator
    first). Same behavior — differs only in signature (name is passed
    explicitly so the tuple-driven wrapping can look up methods by string).
    """

    @wraps(method)
    async def wrapper(self: PerBackendSqliteCache, row: dict[str, Any]) -> None:
        try:
            await method(self, row)
        except sqlite3.IntegrityError as e:
            entity = name.removeprefix("upsert_")
            raise ConflictError(
                f"{self._BACKEND} {entity} {row.get('id')!r} cache write failed: {e}"
            ) from e

    wrapper._integrity_wrapped = True  # type: ignore[attr-defined]
    return wrapper


class TransactionBlock:
    """One open ``transaction()`` block: its connection and the callbacks to run after COMMIT."""

    __slots__ = ("_on_commit", "conn", "ended", "owner")

    def __init__(self, owner: object, conn: aiosqlite.Connection) -> None:
        self.owner = owner
        self.conn = conn
        self.ended = False
        self._on_commit: list[Callable[[], None]] = []

    def on_commit(self, callback: Callable[[], None]) -> None:
        """Run ``callback`` once the block has committed; it is dropped if the block rolls back."""
        self._on_commit.append(callback)

    def run_commit_callbacks(self) -> None:
        callbacks, self._on_commit = self._on_commit, []
        for callback in callbacks:
            callback()


_active_transaction: ContextVar[TransactionBlock | None] = ContextVar(
    "notesmcp_sqlite_transaction", default=None
)


class SqliteCacheBase(CacheHost):
    """Shared async aiosqlite lifecycle plus per-backend filtered reads and deps."""

    _BACKEND: ClassVar[str] = "sqlite_cache"
    _MIGRATIONS_DIR: ClassVar[Path] = Path()
    _NOT_OPEN_MESSAGE: ClassVar[str] = "cache not opened"

    def __init__(
        self, *, path: Path, keep_migration_backups: int = _KEEP_PRE_MIGRATE_BACKUPS
    ) -> None:
        self._path = path
        self._keep_migration_backups = keep_migration_backups
        self._conn: aiosqlite.Connection | None = None
        self._writer: aiosqlite.Connection | None = None
        self._tx_lock = asyncio.Lock()

    async def open(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await self._open_connection()
        if str(self._path) != ":memory:":
            self._writer = await self._open_connection()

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
        """
        async with self._tx_lock:
            conn = self._writer or self._require_conn()
            block = TransactionBlock(self, conn)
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
            if commit:
                block.run_commit_callbacks()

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

    def _current_transaction(self) -> TransactionBlock | None:
        """The live ``transaction()`` block of this cache in the current task, if any."""
        block = _active_transaction.get()
        if block is None or block.owner is not self or block.ended:
            return None
        return block

    async def close(self) -> None:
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
        if pending and applied:
            await self._backup_before_migrate(pending[-1][0])
        for version, migration in pending:
            sql = migration.read_text(encoding="utf-8")
            try:
                await self._run_migration_sql(version, sql)
                await conn.execute(
                    "INSERT INTO _schema_version(version, applied_at) VALUES (?, ?)",
                    (version, datetime.now(UTC).isoformat()),
                )
            except sqlite3.Error as e:
                raise AdapterError(
                    backend=self._BACKEND, message=f"migration {version} failed: {e}"
                ) from e

    async def backup_to(self, dest: Path) -> None:
        """Write a consistent online copy of the database to ``dest`` (never overwrites)."""
        if dest.exists():
            raise FileExistsError(f"refusing to overwrite existing file: {dest}")
        conn = self._require_conn()
        target = sqlite3.connect(str(dest))
        try:
            await conn.backup(target)
        finally:
            target.close()

    async def _backup_before_migrate(self, target_version: int) -> None:
        """Copy an existing database aside before upgrading its schema; keep the newest few."""
        if str(self._path) == ":memory:":
            return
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

    async def _run_migration_sql(self, version: int, sql: str) -> None:
        """Apply one migration file's SQL. Override to special-case a version."""
        conn = self._require_conn()
        await conn.executescript(sql)

    async def schema_versions(self) -> list[int]:
        conn = self._require_conn()
        async with conn.execute("SELECT version FROM _schema_version ORDER BY version") as cur:
            return [row[0] async for row in cur]

    def _require_conn(self) -> aiosqlite.Connection:
        block = self._current_transaction()
        if block is not None:
            return block.conn
        if self._conn is None:
            raise AdapterError(backend=self._BACKEND, message=self._NOT_OPEN_MESSAGE)
        return self._conn


class PerBackendSqliteCache(SqliteCacheBase):
    """Adds shared filtered-reads and dependency CRUD on top of SqliteCacheBase.

    All five per-backend caches (azure, github, notion, todoist, blob) share the
    same `<prefix>_items`, `<prefix>_item_tags`, `<prefix>_dependencies`, and
    `<prefix>_items_fts` schema. The unified cache uses different table names
    and stays on `SqliteCacheBase` directly.
    """

    _TABLE_PREFIX: ClassVar[str] = ""
    _DEPS_TABLE: ClassVar[str] = ""
    _FTS_TABLE: ClassVar[str] = ""
    _PROJECTS_TABLE: ClassVar[str | None] = None
    # Columns the remote source does not own; preserved across re-sync upserts.
    _LOCAL_ONLY_FIELDS: ClassVar[tuple[str, ...]] = ()
    # Subclass upsert methods wrapped by `__init_subclass__` so a SQLite
    # IntegrityError surfaces as the project-rooted `ConflictError` regardless
    # of which adapter raised it. Each entry is the public method name. Future
    # subclasses adding new upsert methods (e.g. `upsert_comment`) MUST extend
    # this tuple in their own `_INTEGRITY_WRAPPED_UPSERTS` override or the new
    # method will leak `sqlite3.IntegrityError` across the adapter boundary.
    _INTEGRITY_WRAPPED_UPSERTS: ClassVar[tuple[str, ...]] = (
        "upsert_item",
        "upsert_project",
        "upsert_tag",
    )

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for name in cls._INTEGRITY_WRAPPED_UPSERTS:
            method = cls.__dict__.get(name)
            if method is None or getattr(method, "_integrity_wrapped", False):
                continue
            setattr(cls, name, _wrap_integrity_to_conflict(method, name))

    # ------------------------------------------------------------------
    # Dialect hooks for the done column
    # ------------------------------------------------------------------

    def _done_predicate(self, value: bool) -> tuple[str, Any]:
        """Return SQL fragment and bind value for the `done` filter.

        Default is the boolean `done` column shared by azure/notion/blob.
        Subclasses that store completion as a state string override this.
        """
        return ("done = ?", int(value))

    def _ready_blocker_predicate(self) -> str:
        """SQL predicate selecting a blocker that still blocks (open or archived)."""
        return "(b.done = 0 OR b.archived = 1)"

    def _is_task_predicate(self, value: bool) -> tuple[str, list[Any]] | tuple[None, None]:
        """SQL fragment for `is_task` filter, or (None, None) when unsupported.

        Default: backend has no `is_task` column; the filter has no effect.
        Subclasses with the column (blob) override.
        """
        return (None, None)

    # ------------------------------------------------------------------
    # Filtered reads
    # ------------------------------------------------------------------

    async def find_item_rows(
        self,
        *,
        project_id: str | None = None,
        tag_ids: frozenset[str] = frozenset(),
        is_task: bool | None = None,
        done: bool | None = None,
        due_before: str | None = None,
        due_after: str | None = None,
        include_snoozed: bool = False,
        include_archived: bool = False,
        ready_only: bool = False,
        limit: int = 100,
        offset: int = 0,
        order_by: OrderBy = "updated",
        order: Order = "desc",
    ) -> list[dict[str, Any]]:
        if self._reject_is_task(is_task):
            return []
        prefix = self._TABLE_PREFIX
        items = f"{prefix}_items"
        item_tags = f"{prefix}_item_tags"
        deps = self._DEPS_TABLE
        conn = self._require_conn()
        sql: list[str] = [
            f"SELECT {items}.*, COALESCE(GROUP_CONCAT({item_tags}.tag_id), '') AS tag_ids_csv "
            f"FROM {items}",
            f"LEFT JOIN {item_tags} ON {item_tags}.item_id = {items}.id",
        ]
        params: list[Any] = []
        wheres: list[str] = []

        if not include_archived:
            wheres.append(f"{items}.archived = 0")
        if not include_snoozed:
            wheres.append(f"({items}.snoozed_until IS NULL OR {items}.snoozed_until <= ?)")
            params.append(datetime.now(UTC).isoformat())
        if project_id is not None:
            wheres.append(f"{items}.project_id = ?")
            params.append(project_id)
        if is_task is not None:
            frag, extra = self._is_task_predicate(is_task)
            if frag is not None and extra is not None:
                wheres.append(f"{items}.{frag}")
                params.extend(extra)
        if done is not None:
            frag, val = self._done_predicate(done)
            wheres.append(f"{items}.{frag}")
            params.append(val)
        if due_before is not None:
            wheres.append(f"{items}.due_at < ?")
            params.append(due_before)
        if due_after is not None:
            wheres.append(f"{items}.due_at >= ?")
            params.append(due_after)
        if tag_ids:
            placeholders = ",".join("?" * len(tag_ids))
            wheres.append(
                f"{items}.id IN ("
                f"SELECT item_id FROM {item_tags} WHERE tag_id IN ({placeholders}) "
                f"GROUP BY item_id HAVING COUNT(DISTINCT tag_id) = ?)"
            )
            params.extend(list(tag_ids))
            params.append(len(tag_ids))
        if ready_only:
            blocker = self._ready_blocker_predicate()
            wheres.append(
                f"NOT EXISTS (SELECT 1 FROM {deps} d JOIN {items} b "
                f"ON b.id = d.blocker_id WHERE d.blocked_id = {items}.id "
                f"AND {blocker})"
            )
        if wheres:
            sql.append("WHERE " + " AND ".join(wheres))
        sql.append(f"GROUP BY {items}.id")
        sql.append(f"ORDER BY {items}.{ORDER_BY_COLUMN[order_by]} {ORDER_DIRECTION[order]}")
        sql.append("LIMIT ? OFFSET ?")
        params.extend([limit, offset])

        async with conn.execute(" ".join(sql), params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    def _reject_is_task(self, is_task: bool | None) -> bool:
        """Return True when the caller asked for a kind this backend cannot have.

        Default: a non-task filter (is_task=False) can never match for backends
        that only store tasks. Backends with a real `is_task` column override
        `_is_task_predicate` and return False here so the predicate is applied
        in SQL instead.
        """
        frag, _ = self._is_task_predicate(True)
        if frag is not None:
            return False
        return is_task is False

    async def count_items(
        self,
        *,
        include_archived: bool = False,
        include_snoozed: bool = False,
    ) -> int:
        """Return cached item count without materializing rows."""
        items = f"{self._TABLE_PREFIX}_items"
        conn = self._require_conn()
        sql = [f"SELECT COUNT(*) FROM {items}"]
        params: list[Any] = []
        wheres: list[str] = []
        if not include_archived:
            wheres.append(f"{items}.archived = 0")
        if not include_snoozed:
            wheres.append(f"({items}.snoozed_until IS NULL OR {items}.snoozed_until <= ?)")
            params.append(datetime.now(UTC).isoformat())
        if wheres:
            sql.append("WHERE " + " AND ".join(wheres))
        async with conn.execute(" ".join(sql), params) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def count_projects(self, *, include_archived: bool = False) -> int:
        """Return cached project count without materializing rows."""
        table = self._PROJECTS_TABLE
        if table is None:
            return 0
        conn = self._require_conn()
        sql = f"SELECT COUNT(*) FROM {table}"
        if not include_archived:
            sql += " WHERE archived = 0"
        async with conn.execute(sql) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def count_tags(self) -> int:
        """Return cached tag count without materializing rows."""
        table = f"{self._TABLE_PREFIX}_tags"
        conn = self._require_conn()
        async with conn.execute(f"SELECT COUNT(*) FROM {table}") as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def base_sync_status(
        self,
        *,
        projects_key: str = "projects_cached",
        tags_key: str = "tags_cached",
    ) -> dict[str, Any]:
        """Return the shared sync_status skeleton: last_sync_at + 3 cached counts.

        Adapters layer backend-specific identity and rate-limit on top. The
        project/tag count keys are renamable so github (`milestones_cached`,
        `labels_cached`) and todoist (`labels_cached`) can keep their names.
        """
        sync_table = f"{self._TABLE_PREFIX}_sync_state"
        conn = self._require_conn()
        async with conn.execute(
            f"SELECT value FROM {sync_table} WHERE key = ?", ("last_sync_at",)
        ) as cur:
            row = await cur.fetchone()
        last_sync_at = row[0] if row else None
        return {
            "last_sync_at": last_sync_at,
            "items_cached": await self.count_items(include_archived=True, include_snoozed=True),
            projects_key: await self.count_projects(include_archived=True),
            tags_key: await self.count_tags(),
        }

    async def search_item_rows(self, text: str, limit: int = 50) -> list[dict[str, Any]]:
        prefix = self._TABLE_PREFIX
        items = f"{prefix}_items"
        item_tags = f"{prefix}_item_tags"
        fts = self._FTS_TABLE
        conn = self._require_conn()
        async with conn.execute(
            f"SELECT {items}.*, "
            f"COALESCE(GROUP_CONCAT({item_tags}.tag_id), '') AS tag_ids_csv "
            f"FROM {fts} JOIN {items} ON {items}.rowid = {fts}.rowid "
            f"LEFT JOIN {item_tags} ON {item_tags}.item_id = {items}.id "
            f"WHERE {fts} MATCH ? AND {items}.archived = 0 "
            f"GROUP BY {items}.id ORDER BY rank LIMIT ?",
            (text, limit),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Item upsert helpers
    # ------------------------------------------------------------------

    async def upsert_item(self, row: dict[str, Any]) -> None:
        """Insert or replace an item row. Subclasses provide the backend-specific SQL."""
        raise NotImplementedError

    async def upsert_item_preserving_local(self, row: dict[str, Any]) -> None:
        """Upsert `row`, copying `_LOCAL_ONLY_FIELDS` from the existing row when present.

        Callers pass a row freshly built from the remote payload. Any locally
        managed columns (snoozed_until, archived flag, etc.) are overlaid from
        the cached row so a re-sync does not clobber state the source does not
        carry.
        """
        if self._LOCAL_ONLY_FIELDS:
            conn = self._require_conn()
            items = f"{self._TABLE_PREFIX}_items"
            async with conn.execute(f"SELECT * FROM {items} WHERE id = ?", (row["id"],)) as cur:
                existing = await cur.fetchone()
            if existing is not None:
                for field in self._LOCAL_ONLY_FIELDS:
                    row[field] = existing[field]
        await self.upsert_item(row)

    # ------------------------------------------------------------------
    # Prefix-only reads/writes shared by the per-backend caches, parameterized by
    # `_TABLE_PREFIX`. Table names never come from caller input — only from a
    # ClassVar the subclass sets, same as `find_item_rows` above.
    # ------------------------------------------------------------------

    async def get_item_row(self, item_id: str) -> dict[str, Any] | None:
        """Return one item row by id, including archived rows, or None."""
        items = f"{self._TABLE_PREFIX}_items"
        conn = self._require_conn()
        async with conn.execute(f"SELECT * FROM {items} WHERE id = ?", (item_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def set_item_archived(self, item_id: str, archived: bool) -> None:
        """Flip the `archived` flag on an item row. No-op if the row is absent."""
        items = f"{self._TABLE_PREFIX}_items"
        conn = self._require_conn()
        await conn.execute(
            f"UPDATE {items} SET archived = ?, updated_at = ? WHERE id = ?",
            (1 if archived else 0, datetime.now(UTC).isoformat(), item_id),
        )

    async def get_tag_id_by_name(self, name: str) -> str | None:
        """Return a tag id by name, or None when the tag is absent."""
        tags = f"{self._TABLE_PREFIX}_tags"
        conn = self._require_conn()
        async with conn.execute(f"SELECT id FROM {tags} WHERE name = ?", (name,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_tag_name(self, tag_id: str) -> str | None:
        """Return a tag name by id, or None when the tag is absent."""
        tags = f"{self._TABLE_PREFIX}_tags"
        conn = self._require_conn()
        async with conn.execute(f"SELECT name FROM {tags} WHERE id = ?", (tag_id,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def list_tag_rows(self) -> list[dict[str, Any]]:
        """Return every tag row ordered by name (ascending)."""
        tags = f"{self._TABLE_PREFIX}_tags"
        conn = self._require_conn()
        async with conn.execute(f"SELECT * FROM {tags} ORDER BY name") as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def list_project_rows(self, include_archived: bool = False) -> list[dict[str, Any]]:
        """Return project rows ordered by lowered name. include_archived defaults off."""
        table = self._PROJECTS_TABLE
        if table is None:
            return []
        conn = self._require_conn()
        sql = f"SELECT * FROM {table}"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY LOWER(name)"
        async with conn.execute(sql) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    @integrity_to_conflict
    async def set_item_tag_ids(self, item_id: str, tag_ids: set[str]) -> None:
        """Replace the full tag set for an item in one transaction."""
        item_tags = f"{self._TABLE_PREFIX}_item_tags"
        async with self.transaction() as conn:
            await conn.execute(f"DELETE FROM {item_tags} WHERE item_id = ?", (item_id,))
            await conn.executemany(
                f"INSERT INTO {item_tags}(item_id, tag_id) VALUES (?, ?)",
                [(item_id, tid) for tid in tag_ids],
            )

    async def get_item_tag_ids(self, item_id: str) -> frozenset[str]:
        """Return the tag-id set attached to `item_id`."""
        item_tags = f"{self._TABLE_PREFIX}_item_tags"
        conn = self._require_conn()
        async with conn.execute(
            f"SELECT tag_id FROM {item_tags} WHERE item_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return frozenset(r[0] for r in rows)

    async def get_sync_state(self, key: str) -> str | None:
        """Read one row from the {prefix}_sync_state key/value table."""
        table = f"{self._TABLE_PREFIX}_sync_state"
        conn = self._require_conn()
        async with conn.execute(f"SELECT value FROM {table} WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_sync_state(self, key: str, value: str) -> None:
        """Upsert one row into the {prefix}_sync_state key/value table."""
        table = f"{self._TABLE_PREFIX}_sync_state"
        conn = self._require_conn()
        await conn.execute(
            f"INSERT INTO {table}(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    async def resolve_tag_names(self, tag_ids: frozenset[TagId]) -> list[str]:
        """Map tag ids to names in one read; raise NotFoundError on any missing id.

        Which missing id appears in the error message follows frozenset iteration order, so
        it is not deterministic.
        """
        by_id = {r["id"]: r["name"] for r in await self.list_tag_rows()}
        names: list[str] = []
        for tid in tag_ids:
            name = by_id.get(str(tid))
            if name is None:
                raise NotFoundError(f"tag {tid} not found")
            names.append(name)
        return names

    # ------------------------------------------------------------------
    # Dependency CRUD
    # ------------------------------------------------------------------

    async def add_dependency(self, blocker_id: str, blocked_id: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            f"INSERT OR IGNORE INTO {self._DEPS_TABLE}(blocker_id, blocked_id) VALUES (?, ?)",
            (blocker_id, blocked_id),
        )

    async def remove_dependency(self, blocker_id: str, blocked_id: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            f"DELETE FROM {self._DEPS_TABLE} WHERE blocker_id = ? AND blocked_id = ?",
            (blocker_id, blocked_id),
        )

    async def list_blockers(self, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            f"SELECT blocker_id FROM {self._DEPS_TABLE} WHERE blocked_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return sorted(r[0] for r in rows)

    async def list_blocked_by(self, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            f"SELECT blocked_id FROM {self._DEPS_TABLE} WHERE blocker_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return sorted(r[0] for r in rows)

    async def has_dep_cycle(self, blocker_id: str, blocked_id: str) -> bool:
        """Walk blocked_id's downstream chain looking for blocker_id."""
        conn = self._require_conn()
        stack: list[str] = [blocked_id]
        seen: set[str] = set()
        while stack:
            current = stack.pop()
            if current == blocker_id:
                return True
            if current in seen:
                continue
            seen.add(current)
            async with conn.execute(
                f"SELECT blocked_id FROM {self._DEPS_TABLE} WHERE blocker_id = ?",
                (current,),
            ) as cur:
                rows = await cur.fetchall()
            stack.extend(r[0] for r in rows)
        return False

    async def get_project_row(self, project_id: str) -> dict[str, Any] | None:
        """Return one project row by id, including archived rows, or None."""
        table = self._PROJECTS_TABLE
        if table is None:
            return None
        conn = self._require_conn()
        async with conn.execute(f"SELECT * FROM {table} WHERE id = ?", (project_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def set_project_archived(self, project_id: str, archived: bool) -> None:
        """Flip the `archived` flag on a project row. No-op if the row is absent."""
        table = self._PROJECTS_TABLE
        if table is None:
            return
        conn = self._require_conn()
        await conn.execute(
            f"UPDATE {table} SET archived = ?, updated_at = ? WHERE id = ?",
            (1 if archived else 0, datetime.now(UTC).isoformat(), project_id),
        )

    async def has_project_ancestor_cycle(self, project_id: str, candidate_parent_id: str) -> bool:
        """Walk parent_id chain from candidate_parent_id; True if project_id is reached."""
        table = self._PROJECTS_TABLE
        if table is None:
            return False
        conn = self._require_conn()
        cursor: str | None = candidate_parent_id
        seen: set[str] = set()
        while cursor is not None:
            if cursor == project_id:
                return True
            if cursor in seen:
                return False
            seen.add(cursor)
            async with conn.execute(
                f"SELECT parent_id FROM {table} WHERE id = ?", (cursor,)
            ) as cur:
                row = await cur.fetchone()
            cursor = row[0] if row else None
        return False


__all__ = ["PerBackendSqliteCache", "SqliteCacheBase"]
