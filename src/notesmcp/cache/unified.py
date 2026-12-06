"""Async SQLite-backed unified cache for the multi-source aggregator.

One `items` table with `source` + `external_id` natural key. Replaces the
old per-backend caches.
"""

from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import aiosqlite

from notesmcp.adapters._sqlite_cache import SqliteCacheBase
from notesmcp.cache._agent_rules import AgentRulesMixin
from notesmcp.cache._aggregates import (
    AggregatesMixin,
    register_text_functions,
    register_time_functions,
)
from notesmcp.cache._assignees import AssigneesMixin
from notesmcp.cache._attachments import AttachmentsMixin
from notesmcp.cache._catalog import CatalogMixin
from notesmcp.cache._changes import ChangesMixin
from notesmcp.cache._idempotency import IdempotencyMixin
from notesmcp.cache._item_rows import ASSIGNEES, ItemRowsMixin
from notesmcp.cache._pins import PinsMixin
from notesmcp.cache._plans import PlansMixin
from notesmcp.cache._priorities import PrioritiesMixin
from notesmcp.cache._project_updates import ProjectUpdatesMixin
from notesmcp.cache._protocols import writes
from notesmcp.cache._provider_store import SourceStore
from notesmcp.cache._purge import PurgeMixin
from notesmcp.cache._record_history import RecordHistoryMixin
from notesmcp.cache._records import RecordsMixin
from notesmcp.cache._recurrence import RecurrenceMixin
from notesmcp.cache._relationships import RelationshipsMixin
from notesmcp.cache._saved_views import SavedViewsMixin
from notesmcp.cache._search import SearchMixin
from notesmcp.cache._snapshot import SnapshotMixin
from notesmcp.cache._types import NO_LIMIT, FtsStatus, ItemTally, utc_iso
from notesmcp.core.errors import ValidationError

logger = logging.getLogger(__name__)

_MIGRATIONS_DIR = Path(__file__).parent / "migrations"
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
    AssigneesMixin,
    AttachmentsMixin,
    AgentRulesMixin,
    ItemRowsMixin,
    PinsMixin,
    ProjectUpdatesMixin,
    PlansMixin,
    PrioritiesMixin,
    RecordsMixin,
    RecordHistoryMixin,
    RecurrenceMixin,
    PurgeMixin,
    SavedViewsMixin,
    CatalogMixin,
    ChangesMixin,
    IdempotencyMixin,
    RelationshipsMixin,
    SearchMixin,
    SnapshotMixin,
    SqliteCacheBase,
):
    """Async SQLite cache shared across all sources."""

    _BACKEND: ClassVar[str] = _BACKEND
    _MIGRATIONS_DIR: ClassVar[Path] = _MIGRATIONS_DIR

    def __init__(
        self,
        *,
        path: str,
        attachments_path: Path | None = None,
        keep_migration_backups: int = 3,
    ) -> None:
        super().__init__(path=Path(path), keep_migration_backups=keep_migration_backups)
        self._change_writes = 0
        self._change_listener: Callable[[dict[str, Any]], None] | None = None
        self.attachments_path = attachments_path
        self._source_stores: dict[str, SourceStore] = {}

    def set_change_listener(self, listener: Callable[[dict[str, Any]], None] | None) -> None:
        """Call ``listener`` (never awaited, must not raise) after each recorded item change."""
        self._change_listener = listener

    async def _prepare_connection(self, conn: aiosqlite.Connection) -> None:
        await register_time_functions(conn)
        await register_text_functions(conn)

    async def migrate(self) -> None:
        await self._align_legacy_unified_columns()
        await super().migrate()
        await self._rename_legacy_tables()

    async def _run_migration_sql(self, version: int, sql: str) -> None:
        if version == 2:
            await self._run_migration_0002(sql)
        else:
            await super()._run_migration_sql(version, sql)

    async def _align_legacy_unified_columns(self) -> None:
        """Add unified-schema columns to legacy items/projects tables in-place.

        Some early local-only DBs created ``items`` / ``projects`` before the
        unified-source schema landed. Later ``CREATE TABLE IF NOT EXISTS``
        migrations did not replace them, so the tables still lack ``source``,
        ``external_id``, and friends. The first migration that references
        ``source`` at the top level then aborts startup. Idempotent: a fresh
        DB (table not yet created) or an already-aligned table is a no-op.
        """
        conn = self._require_conn()
        # If items doesn't exist yet, migration 0001 will create it with the
        # correct unified shape.
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='items'"
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return
        items_cols = await self._column_names("items")
        if "source" not in items_cols:
            await conn.execute("ALTER TABLE items ADD COLUMN source TEXT NOT NULL DEFAULT 'local'")
            logger.info("aligned_legacy_items_added_source")
        if "external_id" not in items_cols:
            await conn.execute("ALTER TABLE items ADD COLUMN external_id TEXT")
            # Local-source rows use id as external_id so (source, external_id) is
            # non-null and the unique key fires correctly on re-upsert.
            await conn.execute("UPDATE items SET external_id = id WHERE external_id IS NULL")
        if "external_url" not in items_cols:
            await conn.execute("ALTER TABLE items ADD COLUMN external_url TEXT")
        if "assigned_to_me" not in items_cols:
            await conn.execute(
                "ALTER TABLE items ADD COLUMN assigned_to_me INTEGER NOT NULL DEFAULT 0"
            )
        if "raw_payload" not in items_cols:
            await conn.execute("ALTER TABLE items ADD COLUMN raw_payload TEXT")
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS items_source_external_uq "
            "ON items(source, external_id)"
        )
        # Projects got the same retrofit treatment.
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='projects'"
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return
        projects_cols = await self._column_names("projects")
        if "source" not in projects_cols:
            await conn.execute(
                "ALTER TABLE projects ADD COLUMN source TEXT NOT NULL DEFAULT 'local'"
            )
            logger.info("aligned_legacy_projects_added_source")
        if "external_id" not in projects_cols:
            await conn.execute("ALTER TABLE projects ADD COLUMN external_id TEXT")
            await conn.execute("UPDATE projects SET external_id = id WHERE external_id IS NULL")
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS projects_source_external_uq "
            "ON projects(source, external_id)"
        )

    async def _column_names(self, table: str) -> set[str]:
        conn = self._require_conn()
        async with conn.execute(f"PRAGMA table_info({table})") as cur:
            return {str(row["name"]) async for row in cur}

    async def _run_migration_0002(self, sql: str) -> None:
        """Run each BLOCK in 0002; skip missing tables or schema-drifted ones per block."""
        conn = self._require_conn()
        async with conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cur:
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
                await conn.execute(block_sql)
                logger.info("migration 0002: copied rows from %s", table_name)
            except sqlite3.OperationalError:
                logger.error(
                    "legacy_migration_block_failed table=%s — data preserved as _legacy_%s_v1",
                    table_name,
                    table_name,
                    exc_info=True,
                )
                if not conn.in_transaction:
                    raise

    async def _rename_legacy_tables(self) -> None:
        """Rename legacy per-backend tables to _legacy_<name>_v1 after migration."""
        conn = self._require_conn()
        async with conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cur:
            present = {row[0] async for row in cur}
        for name in _LEGACY_TABLE_NAMES:
            legacy_name = f"_legacy_{name}_v1"
            if name in present and legacy_name not in present:
                await conn.execute(f'ALTER TABLE "{name}" RENAME TO "{legacy_name}"')
                logger.info("renamed legacy table %s -> %s", name, legacy_name)

    async def list_tables(self) -> list[str]:
        conn = self._require_conn()
        async with conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cur:
            return [row["name"] async for row in cur]

    async def verify_write_path(self) -> str | None:
        """Insert, update and delete one probe item and roll everything back.

        Returns the SQLite error text when the schema cannot take an item write (a trigger or the
        search index points at a table that is not there), otherwise ``None``. Nothing is kept: no
        row, no change-log entry, no search entry.
        """
        probe = "write-probe"
        async with self.transaction(commit=False) as conn:
            try:
                await self.upsert_item(id=probe, source="local", external_id=None, title="probe")
                await conn.execute(
                    "UPDATE items SET title = ? WHERE id = ?", ("probe edited", probe)
                )
                await conn.execute("DELETE FROM items WHERE id = ?", (probe,))
            except sqlite3.Error as exc:
                return str(exc)
        return None

    @writes
    async def upsert_item(
        self,
        *,
        id: str,
        source: str,
        external_id: str | None,
        title: str,
        body: str = "",
        external_url: str | None = None,
        is_task: bool = False,
        done: bool = False,
        done_at: datetime | None = None,
        due_at: datetime | None = None,
        snoozed_until: datetime | None = None,
        project_id: str | None = None,
        assigned_to_me: bool = False,
        archived: bool = False,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
        raw_payload: str | None = None,
    ) -> str:
        """Insert or update the row for ``(source, external_id)``; returns the id it is stored as.

        A row already stored for that pair keeps its id, so the returned id can differ from ``id``.
        """
        item_id, _ = await self.upsert_item_reporting(
            id=id,
            source=source,
            external_id=external_id,
            title=title,
            body=body,
            external_url=external_url,
            is_task=is_task,
            done=done,
            done_at=done_at,
            due_at=due_at,
            snoozed_until=snoozed_until,
            project_id=project_id,
            assigned_to_me=assigned_to_me,
            archived=archived,
            created_at=created_at,
            updated_at=updated_at,
            raw_payload=raw_payload,
        )
        return item_id

    @writes
    async def upsert_item_reporting(
        self,
        *,
        id: str,
        source: str,
        external_id: str | None,
        title: str,
        body: str = "",
        external_url: str | None = None,
        is_task: bool = False,
        done: bool = False,
        done_at: datetime | None = None,
        due_at: datetime | None = None,
        snoozed_until: datetime | None = None,
        project_id: str | None = None,
        assigned_to_me: bool = False,
        archived: bool = False,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
        raw_payload: str | None = None,
    ) -> tuple[str, bool]:
        """``upsert_item``, also answering whether the row was written (False: it was unchanged)."""
        if not source:
            raise ValidationError(field="source", reason="must not be empty")
        conn = self._require_conn()
        now = datetime.now(UTC)
        # Local-source rows use id as external_id so (source, external_id) is
        # never NULL and ON CONFLICT fires correctly on re-upsert.
        effective_external_id = external_id if external_id is not None else id
        written = await conn.execute(
            """
            INSERT INTO items (
              id, source, external_id, external_url, title, body,
              is_task, done, done_at, due_at, snoozed_until,
              project_id, assigned_to_me, archived,
              created_at, updated_at, raw_payload
            ) VALUES (
              ?, ?, ?, ?, ?, ?,
              ?, ?, ?, ?, ?,
              ?, ?, ?,
              ?, ?, ?
            )
            ON CONFLICT(source, external_id) DO UPDATE SET
              external_url   = excluded.external_url,
              title          = excluded.title,
              body           = excluded.body,
              is_task        = excluded.is_task,
              done           = excluded.done,
              done_at        = excluded.done_at,
              due_at         = excluded.due_at,
              snoozed_until  = excluded.snoozed_until,
              project_id     = excluded.project_id,
              assigned_to_me = excluded.assigned_to_me,
              archived       = excluded.archived,
              updated_at     = excluded.updated_at,
              raw_payload    = excluded.raw_payload,
              is_placeholder = 0
            -- An unchanged re-sync writes nothing: a write re-indexes search and moves the graph.
            WHERE items.is_placeholder <> 0
               OR items.external_url IS NOT excluded.external_url
               OR items.title IS NOT excluded.title
               OR items.body IS NOT excluded.body
               OR items.is_task IS NOT excluded.is_task
               OR items.done IS NOT excluded.done
               OR items.done_at IS NOT excluded.done_at
               OR items.due_at IS NOT excluded.due_at
               OR items.snoozed_until IS NOT excluded.snoozed_until
               OR items.project_id IS NOT excluded.project_id
               OR items.assigned_to_me IS NOT excluded.assigned_to_me
               OR items.archived IS NOT excluded.archived
               OR items.updated_at IS NOT excluded.updated_at
               OR items.raw_payload IS NOT excluded.raw_payload
            """,
            (
                id,
                source,
                effective_external_id,
                external_url,
                title,
                body,
                int(is_task),
                int(done),
                utc_iso(done_at) if done_at else None,
                due_at.isoformat() if due_at else None,
                snoozed_until.isoformat() if snoozed_until else None,
                project_id,
                int(assigned_to_me),
                int(archived),
                utc_iso(created_at or now),
                utc_iso(updated_at or now),
                raw_payload,
            ),
        )
        async with conn.execute(
            "SELECT id FROM items WHERE source = ? AND external_id = ?",
            (source, effective_external_id),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError(f"upsert stored no row for {source}:{effective_external_id}")
        return str(row[0]), written.rowcount > 0

    async def get_item_rows_by_ids(self, ids: list[str]) -> list[dict[str, Any]]:
        """Item rows for ``ids`` (any order); unknown ids are skipped."""
        if not ids:
            return []
        conn = self._require_conn()
        rows: list[dict[str, Any]] = []
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with conn.execute(
                f"SELECT *, {ASSIGNEES} FROM items WHERE id IN ({placeholders})", chunk
            ) as cur:
                rows.extend([dict(r) async for r in cur])
        return rows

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
        store = self._source_stores.get(name)
        if store is None:
            store = self._source_stores[name] = SourceStore(self, name)
        return store

    async def get_item_row(self, id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute(f"SELECT *, {ASSIGNEES} FROM items WHERE id = ?", (id,)) as cur:
            async for row in cur:
                return dict(row)
        return None

    async def get_item_by_external(self, *, source: str, external_id: str) -> dict[str, Any] | None:
        """Indexed lookup of a single item via the UNIQUE(source, external_id) key.

        Unfiltered: returns archived and snoozed rows too, since the UNIQUE
        index covers all rows. Callers reusing an internal id only need
        identity, not visibility.
        """
        conn = self._require_conn()
        async with conn.execute(
            "SELECT * FROM items WHERE source = ? AND external_id = ? LIMIT 1",
            (source, external_id),
        ) as cur:
            async for row in cur:
                return dict(row)
        return None

    async def get_items_by_external_ids(
        self, *, source: str, external_ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        """Rows of ``source`` keyed by external id, one query per 500 ids; unknown ids skipped."""
        conn = self._require_conn()
        found: dict[str, dict[str, Any]] = {}
        for start in range(0, len(external_ids), 500):
            chunk = external_ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with conn.execute(
                f"SELECT * FROM items WHERE source = ? AND external_id IN ({placeholders})",
                (source, *chunk),
            ) as cur:
                async for row in cur:
                    found[str(row["external_id"])] = dict(row)
        return found

    async def verify_connection(self) -> None:
        """Raise when the database does not answer a trivial query (readiness)."""
        async with self._require_conn().execute("SELECT 1") as cur:
            await cur.fetchone()

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[aiosqlite.Connection]:
        """Yield the open aiosqlite connection; does not close it on exit."""
        yield self._require_conn()


__all__ = ["NO_LIMIT", "FtsStatus", "ItemTally", "UnifiedCache"]
