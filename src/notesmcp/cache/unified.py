"""Async SQLite-backed unified cache for the multi-source aggregator.

One `items` table with `source` + `external_id` natural key. Replaces the
old per-backend caches.
"""

from __future__ import annotations

import asyncio
import copy as _copy
import logging
import re
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, ClassVar, cast

from notesmcp.cache._aggregates import AggregatesMixin
from notesmcp.cache._api_keys import ApiKeysMixin
from notesmcp.cache._app_settings import AppSettingsMixin
from notesmcp.cache._assignees import AssigneesMixin
from notesmcp.cache._attachments import AttachmentsMixin
from notesmcp.cache._catalog import CatalogMixin
from notesmcp.cache._changes import ChangesMixin
from notesmcp.cache._comments import CommentsMixin
from notesmcp.cache._credentials import CredentialsMixin
from notesmcp.cache._host import CacheBase
from notesmcp.cache._idempotency import IdempotencyMixin
from notesmcp.cache._item_columns import ROW_EXTRAS
from notesmcp.cache._item_rows import ItemRowsMixin
from notesmcp.cache._pins import PinsMixin
from notesmcp.cache._plans import PlansMixin
from notesmcp.cache._priorities import PrioritiesMixin
from notesmcp.cache._project_people import ProjectPeopleMixin
from notesmcp.cache._project_updates import ProjectUpdatesMixin
from notesmcp.cache._protocols import writes
from notesmcp.cache._provider_store import SourceStore
from notesmcp.cache._purge import PurgeMixin
from notesmcp.cache._recurrence import RecurrenceMixin
from notesmcp.cache._relationships import RelationshipsMixin
from notesmcp.cache._remote_keys import RemoteKeysMixin
from notesmcp.cache._saved_views import SavedViewsMixin
from notesmcp.cache._search import SearchMixin
from notesmcp.cache._snapshot import SnapshotMixin
from notesmcp.cache._sync_state import SyncStateMixin
from notesmcp.cache._types import NO_LIMIT, FtsStatus, ItemTally, in_fence
from notesmcp.cache._webhooks import WebhooksMixin
from notesmcp.cache.agents import AgentStore
from notesmcp.cache.records import RecordStore
from notesmcp.core.errors import AdapterError, ConfigError, NotesMCPError
from notesmcp.core.fence import Fence
from notesmcp.core.mentions import mentioned_ids
from notesmcp.storage.contract import Backend, Database
from notesmcp.storage.sqlite.driver import SqliteDatabase
from notesmcp.storage.url import DatabaseUrl

logger = logging.getLogger(__name__)

# The migration after which the bodies already cached are indexed for mention: searches.
_MENTION_BACKFILL_VERSION = 47
_FENCED_COPIES_KEPT = 8

_MIGRATIONS_DIR = Path(__file__).parents[1] / "storage" / "sqlite" / "migrations"
_POSTGRES_MIGRATIONS_DIR = Path(__file__).parents[1] / "storage" / "postgres" / "migrations"
_BACKEND = "unified_cache"

# Legacy table names from pre-unified per-backend caches.
_LEGACY_TABLE_NAMES = [
    "gh_items",
    "td_items",
    "az_items",
    "nt_items",
    "blob_items",
]

# Regex to split 0002's SQL into named blocks by the BLOCK:/END_BLOCK markers.
_BLOCK_RE = re.compile(
    r"--\s*BLOCK:(\w+)\n(.*?)--\s*END_BLOCK",
    re.DOTALL,
)


class UnifiedCache(
    AggregatesMixin,
    ApiKeysMixin,
    AppSettingsMixin,
    AssigneesMixin,
    AttachmentsMixin,
    CommentsMixin,
    ItemRowsMixin,
    PinsMixin,
    ProjectPeopleMixin,
    ProjectUpdatesMixin,
    PlansMixin,
    PrioritiesMixin,
    RecurrenceMixin,
    PurgeMixin,
    SavedViewsMixin,
    CatalogMixin,
    CredentialsMixin,
    ChangesMixin,
    IdempotencyMixin,
    RelationshipsMixin,
    RemoteKeysMixin,
    SearchMixin,
    SnapshotMixin,
    SyncStateMixin,
    WebhooksMixin,
    CacheBase,
):
    """The cache every source writes into, on SQLite or Postgres."""

    _BACKEND: ClassVar[str] = _BACKEND
    _MIGRATIONS_DIR: ClassVar[Path] = _MIGRATIONS_DIR
    _POSTGRES_MIGRATIONS_DIR: ClassVar[Path | None] = _POSTGRES_MIGRATIONS_DIR

    def __init__(
        self,
        *,
        path: str | None = None,
        database: Database | None = None,
        attachments_path: Path | None = None,
        keep_migration_backups: int = 3,
    ) -> None:
        if (path is None) == (database is None):
            raise ValueError("UnifiedCache takes a path or a database, not both")
        if database is None:
            database = SqliteDatabase(
                Path(str(path)),
                label=_BACKEND,
                not_open_message="cache not opened",
                keep_migration_backups=keep_migration_backups,
            )
        super().__init__(database=database)
        self._change_listener: Callable[[dict[str, Any]], None] | None = None
        self.attachments_path = attachments_path
        self._source_stores: dict[str, SourceStore] = {}
        # Set on a copy from fenced(): every read it makes keeps to these projects.
        self._fence: Fence | None = None
        # Agent tables are server-wide: a fenced copy shares this one store.
        self.agents = AgentStore(database=database)
        self._fenced_copies: OrderedDict[Fence, UnifiedCache] = OrderedDict()

    @property
    def records(self) -> RecordStore:
        """The record queries on this cache's database and fence (a fenced copy or a read
        snapshot has its own, so the store is rebuilt when either differs)."""
        store: RecordStore | None = self.__dict__.get("_record_store")
        if store is None or store._db is not self._db or store._fence is not self._fence:
            store = RecordStore(database=self._db, fence=self._fence)
            self._record_store = store
        return store

    @classmethod
    def open_url(
        cls,
        url: DatabaseUrl,
        *,
        attachments_path: Path | None = None,
        pool_max: int = 5,
        handoff_wait_s: int = 0,
        keep_migration_backups: int = 3,
    ) -> UnifiedCache:
        """The cache on the database ``url`` names (not opened yet, like the constructor).

        ``handoff_wait_s`` (Postgres only) lets a server starting beside another take the
        database over; see ``PostgresDatabase``.
        """
        if url.backend is Backend.SQLITE and url.path is not None:
            return cls(
                path=str(url.path),
                attachments_path=attachments_path,
                keep_migration_backups=keep_migration_backups,
            )
        if url.dsn is None:
            raise ConfigError(f"NOTESMCP_DATABASE_URL: no driver for a {url.backend} database")
        from notesmcp.storage.postgres.driver import PostgresDatabase

        database = PostgresDatabase(
            url.dsn,
            label=_BACKEND,
            not_open_message="cache not opened",
            pool_max=pool_max,
            handoff_wait_s=handoff_wait_s,
        )
        return cls(database=database, attachments_path=attachments_path)

    def get_fenced_copy(self, fence: Fence) -> UnifiedCache:
        """This cache narrowed to a fenced key's projects: shares every connection, opens none.

        Copies are kept for the last few fences, so a request asking many times builds one.
        """
        root = cast(UnifiedCache, self._root)
        copy = root._fenced_copies.get(fence)
        if copy is None:
            copy = _copy.copy(root)
            copy._fence = fence
            root._fenced_copies[fence] = copy
            while len(root._fenced_copies) > _FENCED_COPIES_KEPT:
                root._fenced_copies.popitem(last=False)
        else:
            root._fenced_copies.move_to_end(fence)
        return copy

    def set_change_listener(self, listener: Callable[[dict[str, Any]], None] | None) -> None:
        """Call ``listener`` (never awaited, must not raise) after each recorded item change."""
        self._change_listener = listener

    async def migrate(self) -> None:
        # Pre-unified SQLite files only; a Postgres database starts from the baseline.
        legacy = self._db.backend is Backend.SQLITE
        if legacy:
            await self._align_legacy_unified_columns()
        await super().migrate()
        if legacy:
            await self._rename_legacy_tables()

    async def _run_migration_sql(self, version: int, sql: str) -> None:
        if version == 2:
            await self._run_migration_0002(sql)
        else:
            await super()._run_migration_sql(version, sql)
        if version == _MENTION_BACKFILL_VERSION:
            await self._index_cached_mentions()

    async def _index_cached_mentions(self) -> None:
        """Index who every cached body mentions; later writes keep the index current."""
        db = self._db
        async with db.query("SELECT id, body FROM items WHERE body LIKE '%@%'") as cur:
            rows = [(str(r[0]), str(r[1] or "")) async for r in cur]
        await db.executemany(
            "INSERT INTO item_mentions (item_id, person_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
            [(item_id, pid) for item_id, body in rows for pid in sorted(mentioned_ids(body))],
        )

    async def _align_legacy_unified_columns(self) -> None:
        """Add unified-schema columns to legacy items/projects tables in-place.

        Some early local-only DBs created ``items`` / ``projects`` before the
        unified-source schema landed. Later ``CREATE TABLE IF NOT EXISTS``
        migrations did not replace them, so the tables still lack ``source``,
        ``external_id``, and friends. The first migration that references
        ``source`` at the top level then aborts startup. Idempotent: a fresh
        DB (table not yet created) or an already-aligned table is a no-op.
        """
        db = self._db
        # If items doesn't exist yet, migration 0001 will create it with the
        # correct unified shape.
        async with db.query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='items'"
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return
        items_cols = await self._column_names("items")
        if "source" not in items_cols:
            await db.execute("ALTER TABLE items ADD COLUMN source TEXT NOT NULL DEFAULT 'local'")
            logger.info("aligned_legacy_items_added_source")
        if "external_id" not in items_cols:
            await db.execute("ALTER TABLE items ADD COLUMN external_id TEXT")
            # Local-source rows use id as external_id so (source, external_id) is
            # non-null and the unique key fires correctly on re-upsert.
            await db.execute("UPDATE items SET external_id = id WHERE external_id IS NULL")
        if "external_url" not in items_cols:
            await db.execute("ALTER TABLE items ADD COLUMN external_url TEXT")
        if "assigned_to_me" not in items_cols:
            await db.execute(
                "ALTER TABLE items ADD COLUMN assigned_to_me INTEGER NOT NULL DEFAULT 0"
            )
        if "raw_payload" not in items_cols:
            await db.execute("ALTER TABLE items ADD COLUMN raw_payload TEXT")
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS items_source_external_uq "
            "ON items(source, external_id)"
        )
        # Projects got the same retrofit treatment.
        async with db.query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='projects'"
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return
        projects_cols = await self._column_names("projects")
        if "source" not in projects_cols:
            await db.execute("ALTER TABLE projects ADD COLUMN source TEXT NOT NULL DEFAULT 'local'")
            logger.info("aligned_legacy_projects_added_source")
        if "external_id" not in projects_cols:
            await db.execute("ALTER TABLE projects ADD COLUMN external_id TEXT")
            await db.execute("UPDATE projects SET external_id = id WHERE external_id IS NULL")
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS projects_source_external_uq "
            "ON projects(source, external_id)"
        )

    async def _column_names(self, table: str) -> set[str]:
        db = self._db
        async with db.query(f"PRAGMA table_info({table})") as cur:
            return {str(row["name"]) async for row in cur}

    async def _run_migration_0002(self, sql: str) -> None:
        """Run each BLOCK in 0002; skip missing tables or schema-drifted ones per block."""
        db = self._db
        async with db.query("SELECT name FROM sqlite_master WHERE type='table'") as cur:
            present = {row[0] async for row in cur}
        for match in _BLOCK_RE.finditer(sql):
            table_name = match.group(1)
            block_sql = match.group(2).strip()
            if table_name not in present:
                logger.debug("migration 0002: skipping block for missing table %s", table_name)
                continue
            # Catch-and-skip: a schema-drifted legacy table does not abort the
            # rest of the migration. Raw rows are preserved by _rename_legacy_tables
            # as _legacy_<name>_v1 — the operator can recover from there.
            try:
                await db.execute(block_sql)
                logger.info("migration 0002: copied rows from %s", table_name)
            except AdapterError:
                logger.error(
                    "legacy_migration_block_failed table=%s — data preserved as _legacy_%s_v1",
                    table_name,
                    table_name,
                    exc_info=True,
                )
                # Some failures end the whole transaction: the later blocks must not run alone.
                if not db.in_transaction():
                    raise

    async def _rename_legacy_tables(self) -> None:
        """Rename legacy per-backend tables to _legacy_<name>_v1 after migration."""
        db = self._db
        async with db.query("SELECT name FROM sqlite_master WHERE type='table'") as cur:
            present = {row[0] async for row in cur}
        for name in _LEGACY_TABLE_NAMES:
            legacy_name = f"_legacy_{name}_v1"
            if name in present and legacy_name not in present:
                await db.execute(f'ALTER TABLE "{name}" RENAME TO "{legacy_name}"')
                logger.info("renamed legacy table %s -> %s", name, legacy_name)

    async def list_tables(self) -> list[str]:
        """The schema's own tables (no engine catalog), on either backend."""
        if self._db.backend is Backend.POSTGRES:
            sql = (
                "SELECT table_name AS name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
            )
        else:
            sql = "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        async with self._db.query(sql) as cur:
            return [row["name"] async for row in cur]

    @writes
    async def verify_write_path(self) -> str | None:
        """Insert, update and delete one probe item and roll everything back.

        Returns the SQLite error text when the schema cannot take an item write (a trigger or the
        search index points at a table that is not there), otherwise ``None``. Nothing is kept: no
        row, no change-log entry, no search entry.
        """
        probe = "write-probe"
        async with self.transaction(commit=False) as db:
            try:
                await self.upsert_item(id=probe, source="local", external_id=None, title="probe")
                await db.execute("UPDATE items SET title = ? WHERE id = ?", ("probe edited", probe))
                await db.execute("DELETE FROM items WHERE id = ?", (probe,))
            except NotesMCPError as exc:  # --doctor shows the database's own words
                return (exc.driver_detail if isinstance(exc, AdapterError) else None) or str(exc)
        return None

    async def get_item_rows_by_ids(self, ids: list[str]) -> list[dict[str, Any]]:
        """Item rows for ``ids`` (any order); unknown ids are skipped."""
        if not ids:
            return []
        db = self._db
        rows: list[dict[str, Any]] = []
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with db.query(
                f"SELECT *, {ROW_EXTRAS} FROM items WHERE id IN ({placeholders})", chunk
            ) as cur:
                rows.extend([dict(r) async for r in cur])
        return [r for r in rows if in_fence(self._fence, r["project_id"])]

    async def delete_attachment_files(self, names: Iterable[str]) -> None:
        """Delete the stored files of attachments whose rows were removed."""
        names = list(names)
        base = self.attachments_path
        if base is None:
            if names:
                logger.warning("attachment_files_left", extra={"count": len(names)})
            return
        for name in names:
            await asyncio.to_thread((base / name).unlink, missing_ok=True)

    def get_source_store(self, name: str) -> SourceStore:
        """This cache narrowed to one source's rows: what a provider is given.

        One store a source, so the changes it records outlive a provider rebuilt with new
        credentials and reach the sync that follows.
        """
        root = cast(UnifiedCache, self._root)
        store = root._source_stores.get(name)
        if store is None:
            store = root._source_stores[name] = SourceStore(root, name)
        return store

    async def get_item_row(self, id: str) -> dict[str, Any] | None:
        db = self._db
        async with db.query(f"SELECT *, {ROW_EXTRAS} FROM items WHERE id = ?", (id,)) as cur:
            async for row in cur:
                return dict(row) if in_fence(self._fence, row["project_id"]) else None
        return None

    async def get_item_by_external(self, *, source: str, external_id: str) -> dict[str, Any] | None:
        """Indexed lookup of a single item via the UNIQUE(source, external_id) key.

        Unfiltered: archived and snoozed rows too, since the UNIQUE index covers all rows and
        callers reusing an internal id need identity, not visibility.
        """
        db = self._db
        async with db.query(
            f"SELECT *, {ROW_EXTRAS} FROM items WHERE source = ? AND external_id = ? LIMIT 1",
            (source, external_id),
        ) as cur:
            async for row in cur:
                return dict(row)
        return None

    async def get_items_by_external_ids(
        self, *, source: str, external_ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        """Rows of ``source`` keyed by external id, one query per 500 ids; unknown ids skipped."""
        db = self._db
        found: dict[str, dict[str, Any]] = {}
        for start in range(0, len(external_ids), 500):
            chunk = external_ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with db.query(
                f"SELECT * FROM items WHERE source = ? AND external_id IN ({placeholders})",
                (source, *chunk),
            ) as cur:
                async for row in cur:
                    found[str(row["external_id"])] = dict(row)
        return found

    async def verify_connection(self) -> None:
        """Raise when the database does not answer a trivial query (readiness)."""
        async with self._db.query("SELECT 1") as cur:
            await cur.fetchone()

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[Any]:
        """The driver's own open connection, for tests that set rows up with raw SQL."""
        yield self._require_conn()


__all__ = ["NO_LIMIT", "FtsStatus", "ItemTally", "UnifiedCache"]
