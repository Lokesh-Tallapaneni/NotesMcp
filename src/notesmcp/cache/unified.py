"""Async SQLite-backed unified cache for the multi-source aggregator.

One `items` table with `source` + `external_id` natural key. Replaces the
old per-backend caches.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import aiosqlite

from notesmcp.adapters._sqlite_cache import SqliteCacheBase
from notesmcp.cache._agent_rules import AgentRulesMixin
from notesmcp.cache._aggregates import AggregatesMixin
from notesmcp.cache._attachments import AttachmentsMixin
from notesmcp.cache._catalog import CatalogMixin
from notesmcp.cache._changes import ChangesMixin
from notesmcp.cache._pins import PinsMixin
from notesmcp.cache._project_updates import ProjectUpdatesMixin
from notesmcp.cache._purge import PurgeMixin
from notesmcp.cache._relationships import RelationshipsMixin
from notesmcp.cache._saved_views import SavedViewsMixin
from notesmcp.cache._search import SearchMixin
from notesmcp.cache._types import NO_LIMIT, FtsStatus, ItemTally, search_filters_sql
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, ItemQuery, Order, OrderBy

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
    AttachmentsMixin,
    AgentRulesMixin,
    PinsMixin,
    ProjectUpdatesMixin,
    PurgeMixin,
    SavedViewsMixin,
    CatalogMixin,
    ChangesMixin,
    RelationshipsMixin,
    SearchMixin,
    SqliteCacheBase,
):
    """Async SQLite cache shared across all sources."""

    _BACKEND: ClassVar[str] = _BACKEND
    _MIGRATIONS_DIR: ClassVar[Path] = _MIGRATIONS_DIR

    def __init__(self, *, path: str) -> None:
        super().__init__(path=Path(path))
        self._change_writes = 0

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
    ) -> None:
        if not source:
            raise ValueError("UnifiedCache.upsert_item requires a non-empty source")
        conn = self._require_conn()
        now = datetime.now(UTC)
        # Local-source rows use id as external_id so (source, external_id) is
        # never NULL and ON CONFLICT fires correctly on re-upsert.
        effective_external_id = external_id if external_id is not None else id
        await conn.execute(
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
                done_at.isoformat() if done_at else None,
                due_at.isoformat() if due_at else None,
                snoozed_until.isoformat() if snoozed_until else None,
                project_id,
                int(assigned_to_me),
                int(archived),
                (created_at or now).isoformat(),
                (updated_at or now).isoformat(),
                raw_payload,
            ),
        )

    async def find_item_rows(
        self,
        *,
        source: str | None = None,
        assigned_to_me: bool | None = None,
        is_task: bool | None = None,
        done: bool | None = None,
        due_before: datetime | None = None,
        due_after: datetime | None = None,
        include_snoozed: bool = False,
        include_archived: bool = False,
        project_id: str | None = None,
        tag_ids: frozenset[str] | None = None,
        no_project: bool = False,
        snoozed_between: tuple[datetime, datetime] | None = None,
        has_due: bool | None = None,
        after: tuple[str, str] | None = None,
        created_after: datetime | None = None,
        done_after: datetime | None = None,
        updated_before: datetime | None = None,
        ready_only: bool = False,
        project_name: str | None = None,
        tags: tuple[str, ...] = (),
        blocked: bool = False,
        assignee: str | None = None,
        item_type: str | None = None,
        state: str | None = None,
        overdue_before: datetime | None = None,
        due_from: datetime | None = None,
        due_until: datetime | None = None,
        no_due: bool = False,
        snoozed_after: datetime | None = None,
        order_by: OrderBy = "updated",
        order: Order = "desc",
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        conn = self._require_conn()
        sql: list[str] = ["SELECT * FROM items"]
        params: list[Any] = []
        wheres: list[str] = ["is_placeholder = 0"]
        if source is not None:
            wheres.append("source = ?")
            params.append(source)
        if assigned_to_me is not None:
            wheres.append("assigned_to_me = ?")
            params.append(int(assigned_to_me))
        if not include_archived:
            wheres.append("archived = 0")
            wheres.append(
                "(project_id IS NULL OR project_id NOT IN "
                "(SELECT id FROM projects WHERE archived = 1))"
            )
        if not include_snoozed:
            wheres.append("(snoozed_until IS NULL OR snoozed_until <= ?)")
            params.append(datetime.now(UTC).isoformat())
        if project_id is not None:
            wheres.append("project_id = ?")
            params.append(project_id)
        if no_project:
            wheres.append("project_id IS NULL")
        if snoozed_between is not None:
            wheres.append("snoozed_until >= ? AND snoozed_until < ?")
            params.extend(t.isoformat() for t in snoozed_between)
        if created_after is not None:
            wheres.append("created_at >= ?")
            params.append(created_after.isoformat())
        if done_after is not None:
            wheres.append("done_at >= ?")
            params.append(done_after.isoformat())
        if updated_before is not None:
            wheres.append("updated_at < ?")
            params.append(updated_before.isoformat())
        if is_task is not None:
            wheres.append("is_task = ?")
            params.append(int(is_task))
        if done is not None:
            wheres.append("done = ?")
            params.append(int(done))
        if due_before is not None:
            wheres.append("due_at < ?")
            params.append(due_before.isoformat())
        if due_after is not None:
            wheres.append("due_at >= ?")
            params.append(due_after.isoformat())
        if has_due is not None:
            wheres.append("due_at IS NOT NULL" if has_due else "due_at IS NULL")
        if tag_ids:
            placeholders = ",".join("?" * len(tag_ids))
            wheres.append(
                f"id IN (SELECT item_id FROM item_tags WHERE tag_id IN ({placeholders}) "
                f"GROUP BY item_id HAVING COUNT(DISTINCT tag_id) = ?)"
            )
            params.extend(list(tag_ids))
            params.append(len(tag_ids))
        if ready_only:
            wheres.append(
                "NOT EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
                "WHERE d.blocked_id = items.id AND (b.done = 0 OR b.archived = 1))"
            )
        named = ItemQuery(
            project_name=project_name,
            tags=tags,
            blocked=blocked,
            assignee=assignee,
            item_type=item_type,
            state=state,
            overdue_before=overdue_before,
            due_from=due_from,
            due_until=due_until,
            no_due=no_due,
            snoozed_after=snoozed_after,
        )
        named_clauses, named_params = search_filters_sql(named)
        wheres.extend(named_clauses)
        params.extend(named_params)
        sort_expr = f"COALESCE({ORDER_BY_COLUMN[order_by]}, '')"
        direction = ORDER_DIRECTION[order]
        if after is not None:
            # Keyset paging: continue strictly after the last row seen, in sort order.
            comparison = ">" if order == "asc" else "<"
            wheres.append(f"({sort_expr}, id) {comparison} (?, ?)")
            params.extend(after)
        if wheres:
            sql.append("WHERE " + " AND ".join(wheres))
        # id is the tie-breaker: a stable total order, so a cursor never skips or repeats rows.
        sql.append(f"ORDER BY {sort_expr} {direction}, id {direction}")
        sql.append("LIMIT ? OFFSET ?")
        params.extend([limit, offset])
        async with conn.execute(" ".join(sql), params) as cur:
            return [dict(row) async for row in cur]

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
                f"SELECT * FROM items WHERE id IN ({placeholders})", chunk
            ) as cur:
                rows.extend([dict(r) async for r in cur])
        return rows

    async def get_item_row(self, id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM items WHERE id = ?", (id,)) as cur:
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

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[aiosqlite.Connection]:
        """Yield the open aiosqlite connection; does not close it on exit."""
        yield self._require_conn()


__all__ = ["NO_LIMIT", "FtsStatus", "ItemTally", "UnifiedCache"]
