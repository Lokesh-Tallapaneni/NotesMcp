"""Async SQLite-backed unified cache for the multi-source aggregator.

One `items` table with `source` + `external_id` natural key. Replaces the
old per-backend caches.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import aiosqlite

from notesmcp.adapters._sqlite_cache import SqliteCacheBase
from notesmcp.core.errors import CycleError
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, LinkType, Order, OrderBy

logger = logging.getLogger(__name__)

# SQLite treats a negative LIMIT as "no limit": for sets that must be exact (assigned-to-me).
NO_LIMIT = -1


@dataclass(slots=True, frozen=True)
class SearchFilters:
    """Structured constraints applied inside a search (a console scope, or ``is:open #tag`` ...)."""

    is_task: bool | None = None
    done: bool | None = None
    no_project: bool = False
    assigned_to_me: bool | None = None
    ready_only: bool = False
    updated_before: datetime | None = None
    project_name: str | None = None
    tags: tuple[str, ...] = ()
    blocked: bool = False
    assignee: str | None = None
    item_type: str | None = None
    state: str | None = None
    overdue_before: datetime | None = None
    due_from: datetime | None = None
    due_until: datetime | None = None
    no_due: bool = False
    snoozed_after: datetime | None = None

    def merge(self, other: SearchFilters | None) -> SearchFilters:
        """Combine two filter sets; where both set a value, ``other`` wins."""
        if other is None:
            return self
        merged: dict[str, Any] = {}
        for name in self.__dataclass_fields__:
            mine, theirs = getattr(self, name), getattr(other, name)
            if name == "tags":
                merged[name] = tuple(dict.fromkeys((*mine, *theirs)))
            elif isinstance(mine, bool):
                merged[name] = mine or theirs
            else:
                merged[name] = theirs if theirs is not None else mine
        return SearchFilters(**merged)

    def sql(self, prefix: str = "") -> tuple[list[str], list[Any]]:
        """``AND`` clauses and parameters; ``prefix`` qualifies columns (``"items."``)."""
        p = prefix
        clauses: list[str] = []
        params: list[Any] = []
        if self.is_task is not None:
            clauses.append(f"{p}is_task = ?")
            params.append(int(self.is_task))
        if self.done is not None:
            clauses.append(f"{p}done = ?")
            params.append(int(self.done))
        if self.no_project:
            clauses.append(f"{p}project_id IS NULL")
        if self.assigned_to_me is not None:
            clauses.append(f"{p}assigned_to_me = ?")
            params.append(int(self.assigned_to_me))
        if self.ready_only:
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
                f"WHERE d.blocked_id = {p}id AND (b.done = 0 OR b.archived = 1))"
            )
        if self.blocked:
            clauses.append(
                "EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
                f"WHERE d.blocked_id = {p}id AND b.done = 0 AND b.archived = 0)"
            )
        if self.updated_before is not None:
            clauses.append(f"{p}updated_at < ?")
            params.append(self.updated_before.isoformat())
        if self.project_name:
            clauses.append(
                f"{p}project_id IN (SELECT id FROM projects WHERE name = ? COLLATE NOCASE)"
            )
            params.append(self.project_name)
        for tag in self.tags:
            clauses.append(
                "EXISTS (SELECT 1 FROM item_tags it JOIN tags t ON t.id = it.tag_id "
                f"WHERE it.item_id = {p}id AND t.name = ? COLLATE NOCASE)"
            )
            params.append(tag)
        if self.assignee:
            clauses.append(
                f"(json_valid({p}raw_payload) AND lower("
                f"COALESCE(json_extract({p}raw_payload, '$.assignee.displayName'), '') || ' ' || "
                f"COALESCE(json_extract({p}raw_payload, '$.assignee.uniqueName'), '')) LIKE ?)"
            )
            params.append(f"%{self.assignee.lower()}%")
        if self.item_type:
            clauses.append(
                f"(json_valid({p}raw_payload) AND "
                f"lower(json_extract({p}raw_payload, '$.work_item_type')) = ?)"
            )
            params.append(self.item_type.lower())
        if self.state:
            clauses.append(
                f"(json_valid({p}raw_payload) AND "
                f"lower(json_extract({p}raw_payload, '$.state')) = ?)"
            )
            params.append(self.state.lower())
        if self.overdue_before is not None:
            clauses.append(f"({p}done = 0 AND {p}due_at IS NOT NULL AND {p}due_at < ?)")
            params.append(self.overdue_before.isoformat())
        if self.due_from is not None:
            clauses.append(f"{p}due_at >= ?")
            params.append(self.due_from.isoformat())
        if self.due_until is not None:
            clauses.append(f"{p}due_at < ?")
            params.append(self.due_until.isoformat())
        if self.no_due:
            clauses.append(f"{p}due_at IS NULL")
        if self.snoozed_after is not None:
            clauses.append(f"({p}snoozed_until IS NOT NULL AND {p}snoozed_until > ?)")
            params.append(self.snoozed_after.isoformat())
        return clauses, params


@dataclass(slots=True, frozen=True)
class FtsStatus:
    """Whether the full-text index covers every item row."""

    items: int
    indexed: int

    @property
    def in_sync(self) -> bool:
        return self.items == self.indexed


@dataclass(slots=True, frozen=True)
class ItemTally:
    """Per-group item counts computed in SQL."""

    total: int
    open_all: int
    open_tasks: int
    done: int


_FTS_TOKEN = re.compile(r"[^\W_]+", flags=re.UNICODE)


def _fts_query(text: str) -> str:
    """Build a safe FTS5 query: each user word becomes a quoted prefix term.

    ``"veloce audi"`` → ``"veloce"* "audi"*`` — implicit AND, prefix match on
    every word, and no way for user input to inject FTS syntax (quotes inside
    a quoted token aren't possible because tokens contain no quote chars).
    Returns "" when the text has no indexable word characters.
    """
    words = _FTS_TOKEN.findall(text)[:12]
    return " ".join(f'"{w}"*' for w in words)


# Same projection the items_search triggers maintain; used to rebuild the index from scratch.
_REINDEX_SQL = """
INSERT INTO items_search(rowid, title, body, ids, tags, project, meta)
SELECT i.rowid, i.title, i.body,
  CASE WHEN i.source = 'local' THEN '' ELSE COALESCE(i.external_id, '') END || ' ' || i.source,
  COALESCE((SELECT group_concat(t.name, ' ') FROM item_tags it JOIN tags t ON t.id = it.tag_id
            WHERE it.item_id = i.id), ''),
  COALESCE((SELECT p.name FROM projects p WHERE p.id = i.project_id), ''),
  CASE WHEN json_valid(i.raw_payload) THEN
    COALESCE(json_extract(i.raw_payload, '$.state'), '') || ' ' ||
    COALESCE(json_extract(i.raw_payload, '$.work_item_type'), '') || ' ' ||
    COALESCE(json_extract(i.raw_payload, '$.assignee.displayName'), '') || ' ' ||
    COALESCE(json_extract(i.raw_payload, '$.assignee.uniqueName'), '')
  ELSE '' END
FROM items i
"""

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


class UnifiedCache(SqliteCacheBase):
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

    async def count_items(
        self,
        *,
        source: str | None = None,
        assigned_to_me: bool | None = None,
        is_task: bool | None = None,
        done: bool | None = None,
        include_archived: bool = True,
    ) -> int:
        """Exact ``COUNT(*)`` of real (non-placeholder) items; never loads rows."""
        conn = self._require_conn()
        wheres = ["is_placeholder = 0"]
        params: list[Any] = []
        if source is not None:
            wheres.append("source = ?")
            params.append(source)
        if assigned_to_me is not None:
            wheres.append("assigned_to_me = ?")
            params.append(int(assigned_to_me))
        if is_task is not None:
            wheres.append("is_task = ?")
            params.append(int(is_task))
        if done is not None:
            wheres.append("done = ?")
            params.append(int(done))
        if not include_archived:
            wheres.append("archived = 0")
        async with conn.execute(
            "SELECT COUNT(*) AS n FROM items WHERE " + " AND ".join(wheres), params
        ) as cur:
            row = await cur.fetchone()
        return int(row["n"]) if row else 0

    async def tally_by(
        self, column: str, *, source: str | None = None, include_archived: bool = False
    ) -> dict[str, ItemTally]:
        """Item counts grouped by ``source`` or ``project_id`` (NULL groups are omitted)."""
        if column not in {"source", "project_id"}:
            raise ValueError(f"cannot tally by {column!r}")
        conn = self._require_conn()
        wheres = ["is_placeholder = 0", f"{column} IS NOT NULL"]
        params: list[Any] = []
        if source is not None:
            wheres.append("source = ?")
            params.append(source)
        if not include_archived:
            wheres.append("archived = 0")
        sql = (
            f"SELECT {column} AS grp, COUNT(*) AS total, "
            "SUM(CASE WHEN done = 0 THEN 1 ELSE 0 END) AS open_all, "
            "SUM(CASE WHEN is_task = 1 AND done = 0 THEN 1 ELSE 0 END) AS open_tasks, "
            "SUM(CASE WHEN done = 1 THEN 1 ELSE 0 END) AS done "
            f"FROM items WHERE {' AND '.join(wheres)} GROUP BY {column}"
        )
        async with conn.execute(sql, params) as cur:
            return {
                str(r["grp"]): ItemTally(
                    total=int(r["total"]),
                    open_all=int(r["open_all"]),
                    open_tasks=int(r["open_tasks"]),
                    done=int(r["done"]),
                )
                async for r in cur
            }

    async def tag_counts(
        self, *, source: str | None = None, include_archived: bool = True
    ) -> dict[str, int]:
        """``{tag_id: item count}`` computed with GROUP BY over ``item_tags``."""
        conn = self._require_conn()
        wheres = ["i.is_placeholder = 0"]
        params: list[Any] = []
        if source is not None:
            wheres.append("i.source = ?")
            params.append(source)
        if not include_archived:
            wheres.append("i.archived = 0")
        sql = (
            "SELECT it.tag_id AS tag_id, COUNT(*) AS n FROM item_tags it "
            f"JOIN items i ON i.id = it.item_id WHERE {' AND '.join(wheres)} GROUP BY it.tag_id"
        )
        async with conn.execute(sql, params) as cur:
            return {str(r["tag_id"]): int(r["n"]) async for r in cur}

    async def daily_counts(
        self, column: str, *, since: datetime, source: str | None = None
    ) -> dict[str, int]:
        """``{YYYY-MM-DD: count}`` of items with created_at or done_at on or after ``since``."""
        if column not in {"created_at", "done_at"}:
            raise ValueError(f"cannot bucket by {column!r}")
        conn = self._require_conn()
        wheres = ["is_placeholder = 0", "archived = 0", f"{column} >= ?"]
        params: list[Any] = [since.isoformat()]
        if source is not None:
            wheres.append("source = ?")
            params.append(source)
        sql = (
            f"SELECT substr({column}, 1, 10) AS day, COUNT(*) AS n FROM items "
            f"WHERE {' AND '.join(wheres)} GROUP BY day"
        )
        async with conn.execute(sql, params) as cur:
            return {str(r["day"]): int(r["n"]) async for r in cur}

    SUMMARY_DIMENSIONS: ClassVar[tuple[str, ...]] = (
        "source",
        "project",
        "status",
        "assignee",
        "tag",
        "due_week",
        "created_month",
        "done_week",
    )

    async def summarize(
        self,
        dimensions: list[str],
        *,
        source: str | None = None,
        is_task: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Counts grouped by up to two dimensions, computed with one SQL ``GROUP BY``.

        Each row carries the group labels and ``count`` / ``open`` / ``done`` / ``overdue`` /
        ``waiting``. Items missing a value land in an explicit bucket (``No project``,
        ``Unassigned``, ``No due date``, ``No tag``, ``Not done``) instead of disappearing.
        """
        if not 1 <= len(dimensions) <= 2:
            raise ValueError("group by one or two dimensions")
        if len(set(dimensions)) != len(dimensions):
            raise ValueError("dimensions must differ")
        unknown = [d for d in dimensions if d not in self.SUMMARY_DIMENSIONS]
        if unknown:
            raise ValueError(f"unknown dimension {unknown[0]!r}")
        today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        blocked = (
            "EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
            "WHERE d.blocked_id = i.id AND b.done = 0 AND b.archived = 0)"
        )
        status = (
            f"CASE WHEN i.done = 1 THEN 'done' WHEN i.due_at IS NOT NULL AND i.due_at < ? "
            f"THEN 'overdue' WHEN {blocked} THEN 'waiting' ELSE 'open' END"
        )
        assignee = (
            "COALESCE(NULLIF(json_extract(i.raw_payload, '$.assignee.displayName'), ''), "
            "NULLIF(json_extract(i.raw_payload, '$.assignee.login'), ''), "
            "NULLIF(json_extract(i.raw_payload, '$.assignee.uniqueName'), ''), 'Unassigned')"
        )
        exprs = {
            "source": "i.source",
            "project": "COALESCE(p.name, 'No project')",
            "status": status,
            "assignee": assignee,
            "tag": "COALESCE(tg.name, 'No tag')",
            "due_week": "COALESCE(strftime('%Y-W%W', i.due_at), 'No due date')",
            "created_month": "strftime('%Y-%m', i.created_at)",
            "done_week": "COALESCE(strftime('%Y-W%W', i.done_at), 'Not done')",
        }
        joins = ["LEFT JOIN projects p ON p.id = i.project_id"]
        if "tag" in dimensions:
            joins.append(
                "LEFT JOIN item_tags it ON it.item_id = i.id LEFT JOIN tags tg ON tg.id = it.tag_id"
            )
        label_params = [today for dim in dimensions if dim == "status"]
        labels = [f"{exprs[dim]} AS g{n}" for n, dim in enumerate(dimensions)]
        params: list[Any] = []
        wheres = ["i.is_placeholder = 0", "i.archived = 0"]
        if source is not None:
            wheres.append("i.source = ?")
            params.append(source)
        if is_task is not None:
            wheres.append("i.is_task = ?")
            params.append(int(is_task))
        group = ", ".join(f"g{n}" for n in range(len(dimensions)))
        sql = (
            f"SELECT {', '.join(labels)}, COUNT(DISTINCT i.id) AS count, "
            "COUNT(DISTINCT CASE WHEN i.done = 0 THEN i.id END) AS open, "
            "COUNT(DISTINCT CASE WHEN i.done = 1 THEN i.id END) AS done, "
            "COUNT(DISTINCT CASE WHEN i.done = 0 AND i.due_at IS NOT NULL AND i.due_at < ? "
            "THEN i.id END) AS overdue, "
            f"COUNT(DISTINCT CASE WHEN i.done = 0 AND {blocked} THEN i.id END) AS waiting "
            f"FROM items i {' '.join(joins)} WHERE {' AND '.join(wheres)} "
            f"GROUP BY {group} ORDER BY count DESC, {group}"
        )
        conn = self._require_conn()
        # Placeholders appear in this order: status label, overdue column, WHERE clause.
        async with conn.execute(sql, [*label_params, today, *params]) as cur:
            rows = [dict(r) async for r in cur]
        return [
            {
                "group": [str(r[f"g{n}"]) for n in range(len(dimensions))],
                "count": int(r["count"]),
                "open": int(r["open"]),
                "done": int(r["done"]),
                "overdue": int(r["overdue"]),
                "waiting": int(r["waiting"]),
            }
            for r in rows
        ]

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

    async def fts_status(self) -> FtsStatus:
        """Item rows vs documents in the search index (docsize holds one row per document)."""
        conn = self._require_conn()
        async with conn.execute("SELECT COUNT(*) AS n FROM items") as cur:
            items = int((await cur.fetchone())["n"])  # type: ignore[index]
        async with conn.execute("SELECT COUNT(*) AS n FROM items_search_docsize") as cur:
            indexed = int((await cur.fetchone())["n"])  # type: ignore[index]
        return FtsStatus(items=items, indexed=indexed)

    async def rebuild_fts(self) -> None:
        """Re-index every item from scratch (repairs drift between items and the index)."""
        conn = self._require_conn()
        await conn.execute("DELETE FROM items_search")
        await conn.execute(_REINDEX_SQL)

    async def optimize_fts(self) -> None:
        """Merge FTS segments; keeps queries fast as the index grows."""
        conn = self._require_conn()
        await conn.execute("INSERT INTO items_search(items_search) VALUES ('optimize')")

    async def get_sync_checkpoint(self, key: str) -> str | None:
        """How far a source has ingested, or None before its first run completes a page."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT checkpoint FROM sync_checkpoints WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["checkpoint"]) if row else None

    async def set_sync_checkpoint(self, key: str, checkpoint: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO sync_checkpoints (key, checkpoint, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET checkpoint = excluded.checkpoint, "
            "updated_at = excluded.updated_at",
            (key, checkpoint, datetime.now(UTC).isoformat()),
        )

    async def clear_sync_checkpoints(self, source: str) -> None:
        """Forget progress for ``source`` (and its per-repo keys) so the next sync is a full one."""
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM sync_checkpoints WHERE key = ? OR key LIKE ?", (source, f"{source}:%")
        )

    async def record_item_change(
        self,
        *,
        item_id: str,
        op: str,
        actor_prefix: str,
        actor_label: str,
        request_id: str | None,
        diff: dict[str, Any] | None = None,
    ) -> None:
        """Append one row to the change log; rows older than 90 days are pruned now and then."""
        conn = self._require_conn()
        now = datetime.now(UTC)
        await conn.execute(
            "INSERT INTO item_changes "
            "(item_id, op, actor_prefix, actor_label, request_id, at, diff) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                item_id,
                op,
                actor_prefix,
                actor_label,
                request_id,
                now.isoformat(),
                json.dumps(diff) if diff else None,
            ),
        )
        self._change_writes += 1
        if self._change_writes % 200 == 0:
            await conn.execute(
                "DELETE FROM item_changes WHERE at < ?", ((now - timedelta(days=90)).isoformat(),)
            )

    HUMAN_ACTORS: ClassVar[tuple[str, ...]] = ("local", "system")

    async def list_unreviewed_changes(self, *, limit: int = 100) -> list[dict[str, Any]]:
        """Changes made by API keys (not the dashboard) that nobody has accepted or reverted."""
        conn = self._require_conn()
        marks = ",".join("?" * len(self.HUMAN_ACTORS))
        async with conn.execute(
            "SELECT c.*, i.title AS item_title, i.source AS item_source FROM item_changes c "
            "LEFT JOIN items i ON i.id = c.item_id "
            "WHERE c.reviewed_at IS NULL AND c.diff IS NOT NULL "
            f"AND c.actor_prefix NOT IN ({marks}) "
            "ORDER BY c.id DESC LIMIT ?",
            (*self.HUMAN_ACTORS, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    async def count_unreviewed_changes(self) -> int:
        conn = self._require_conn()
        marks = ",".join("?" * len(self.HUMAN_ACTORS))
        async with conn.execute(
            "SELECT COUNT(*) FROM item_changes WHERE reviewed_at IS NULL AND diff IS NOT NULL "
            f"AND actor_prefix NOT IN ({marks})",
            self.HUMAN_ACTORS,
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def get_change(self, change_id: int) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM item_changes WHERE id = ?", (change_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def mark_change_reviewed(self, change_id: int, state: str) -> bool:
        """Record a review outcome (``accepted`` or ``reverted``); False if already reviewed."""
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE item_changes SET reviewed_at = ?, review_state = ? "
            "WHERE id = ? AND reviewed_at IS NULL",
            (datetime.now(UTC).isoformat(), state, change_id),
        )
        return cur.rowcount > 0

    async def last_change_by_actor(self) -> dict[str, dict[str, Any]]:
        """The most recent change made by each key prefix (for the "connected agents" panel)."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT c.* FROM item_changes c JOIN ("
            "SELECT actor_prefix, MAX(id) AS mid FROM item_changes GROUP BY actor_prefix) m "
            "ON m.mid = c.id"
        ) as cur:
            return {str(r["actor_prefix"]): dict(r) async for r in cur}

    async def list_item_changes(self, item_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        """Changes to one item, newest first."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT * FROM item_changes WHERE item_id = ? ORDER BY id DESC LIMIT ?",
            (item_id, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    async def latest_changes(self, item_ids: list[str]) -> dict[str, dict[str, Any]]:
        """The most recent change per item, for list views that show who touched what."""
        if not item_ids:
            return {}
        conn = self._require_conn()
        out: dict[str, dict[str, Any]] = {}
        for start in range(0, len(item_ids), 500):
            chunk = item_ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with conn.execute(
                "SELECT c.* FROM item_changes c JOIN ("
                "SELECT item_id, MAX(id) AS mid FROM item_changes "
                f"WHERE item_id IN ({placeholders}) GROUP BY item_id) m ON m.mid = c.id",
                chunk,
            ) as cur:
                async for row in cur:
                    out[str(row["item_id"])] = dict(row)
        return out

    async def get_idempotent_item_id(self, key: str) -> str | None:
        """Item id recorded for an idempotency key, or None."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT item_id FROM idempotency_keys WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["item_id"]) if row else None

    async def record_idempotency_key(self, *, key: str, item_id: str, now: datetime) -> None:
        """Remember ``key`` -> ``item_id``; keys older than a day are dropped."""
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM idempotency_keys WHERE created_at < ?",
            ((now - timedelta(days=1)).isoformat(),),
        )
        await conn.execute(
            "INSERT OR IGNORE INTO idempotency_keys (key, item_id, created_at) VALUES (?, ?, ?)",
            (key, item_id, now.isoformat()),
        )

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

    async def search_item_rows(
        self,
        text: str,
        *,
        limit: int = 50,
        offset: int = 0,
        source: str | None = None,
        filters: SearchFilters | None = None,
    ) -> list[dict[str, Any]]:
        """Relevance-ranked search over title, body, ids, tags, project and provider metadata.

        FTS5 ``MATCH`` on ``items_search`` with the porter tokenizer. User text is sanitized into
        quoted prefix terms so FTS query syntax cannot be injected. Exact id / title matches rank
        first, then bm25 (title and id columns weighted up) with a boost for open and recently
        updated items. A query with no indexable words (``is:open`` alone) lists matching items
        newest-first instead.
        """
        pairs = await self.search_items_with_snippets(
            text, limit=limit, offset=offset, source=source, filters=filters
        )
        return [row for row, _ in pairs]

    async def search_items_with_snippets(
        self,
        text: str,
        *,
        limit: int = 50,
        offset: int = 0,
        source: str | None = None,
        filters: SearchFilters | None = None,
    ) -> list[tuple[dict[str, Any], str]]:
        """Like :meth:`search_item_rows` but also returns a highlighted snippet.

        ``[`` / ``]`` mark matched terms. The snippet comes from whichever column matched best,
        so title-only and id-only matches get one too.
        """
        sanitized = _fts_query(text)
        if not sanitized:
            rows = await self._list_matching(
                text, limit=limit, offset=offset, source=source, filters=filters
            )
            return [(r, "") for r in rows]
        conn = self._require_conn()
        sql = (
            "SELECT items.*, snippet(items_search, -1, '[', ']', ' ', 12) AS _snippet "
            "FROM items_search JOIN items ON items.rowid = items_search.rowid "
            "WHERE items_search MATCH ? AND items.archived = 0 AND items.is_placeholder = 0"
        )
        params: list[Any] = [sanitized]
        if source is not None:
            sql += " AND items.source = ?"
            params.append(source)
        if filters is not None:
            extra, extra_params = filters.sql("items.")
            for clause in extra:
                sql += f" AND {clause}"
            params.extend(extra_params)
        raw = text.strip().lower()
        sql += (
            " ORDER BY (lower(items.title) = ? OR lower(items.external_id) = ? "
            "OR lower(items.external_id) LIKE ?) DESC, "
            "ROUND(bm25(items_search, 5.0, 1.0, 8.0, 2.0, 1.0, 1.0) "
            "* CASE WHEN items.done = 0 THEN 1.25 ELSE 1.0 END "
            "- 0.5 / (1.0 + MAX(0.0, julianday('now') - julianday(items.updated_at)) / 30.0), 6), "
            "items.id "
            "LIMIT ? OFFSET ?"
        )
        params.extend([raw, raw, f"%#{raw.lstrip('#')}", limit, offset])
        try:
            async with conn.execute(sql, params) as cur:
                out: list[tuple[dict[str, Any], str]] = []
                async for row in cur:
                    d = dict(row)
                    snip = str(d.pop("_snippet", "") or "")
                    out.append((d, snip))
                return out
        except sqlite3.OperationalError:  # pragma: no cover - sanitizer guards
            logger.warning("fts_query_failed_falling_back", extra={"q": sanitized})
        rows = await self._list_matching(
            text, limit=limit, offset=offset, source=source, filters=filters
        )
        return [(r, "") for r in rows]

    async def _list_matching(
        self,
        text: str,
        *,
        limit: int,
        source: str | None,
        offset: int = 0,
        filters: SearchFilters | None = None,
    ) -> list[dict[str, Any]]:
        """Substring match (wildcards in user text escaped) or, with no text, filters only."""
        conn = self._require_conn()
        sql = "SELECT * FROM items WHERE archived = 0 AND is_placeholder = 0"
        params: list[Any] = []
        if text.strip():
            escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            sql += " AND (title LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\')"
            params += [like, like]
        if source is not None:
            sql += " AND source = ?"
            params.append(source)
        if filters is not None:
            extra, extra_params = filters.sql()
            for clause in extra:
                sql += f" AND {clause}"
            params.extend(extra_params)
        sql += " ORDER BY updated_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        async with conn.execute(sql, params) as cur:
            return [dict(row) async for row in cur]

    async def _search_items_like(
        self,
        text: str,
        *,
        limit: int,
        source: str | None,
        offset: int = 0,
        filters: SearchFilters | None = None,
    ) -> list[dict[str, Any]]:
        return await self._list_matching(
            text, limit=limit, source=source, offset=offset, filters=filters
        )

    async def upsert_project(
        self,
        *,
        id: str,
        source: str,
        external_id: str | None,
        name: str,
        parent_id: str | None = None,
        archived: bool = False,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ) -> None:
        conn = self._require_conn()
        now = datetime.now(UTC)
        # Same NULL-key normalisation as upsert_item: local projects with no
        # external_id store id-as-external-id so (source, external_id) is
        # always non-NULL and ON CONFLICT fires correctly on re-upsert.
        effective_external_id = external_id if external_id is not None else id
        await conn.execute(
            """
            INSERT INTO projects (
              id, source, external_id, parent_id, name, archived, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, external_id) DO UPDATE SET
              name       = excluded.name,
              parent_id  = excluded.parent_id,
              archived   = excluded.archived,
              updated_at = excluded.updated_at
            """,
            (
                id,
                source,
                effective_external_id,
                parent_id,
                name,
                int(archived),
                (created_at or now).isoformat(),
                (updated_at or now).isoformat(),
            ),
        )

    async def get_project_by_external(
        self, *, source: str, external_id: str
    ) -> dict[str, Any] | None:
        """Indexed lookup of a single project via the UNIQUE(source, external_id) key."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT * FROM projects WHERE source = ? AND external_id = ? LIMIT 1",
            (source, external_id),
        ) as cur:
            async for row in cur:
                return dict(row)
        return None

    async def get_project_row(self, project_id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)) as cur:
            async for row in cur:
                return dict(row)
        return None

    async def list_project_rows(self, *, source: str | None = None) -> list[dict[str, Any]]:
        conn = self._require_conn()
        sql = "SELECT * FROM projects"
        params: list[Any] = []
        if source is not None:
            sql += " WHERE source = ?"
            params.append(source)
        sql += " ORDER BY name"
        async with conn.execute(sql, params) as cur:
            return [dict(row) async for row in cur]

    async def upsert_tag(self, *, id: str, name: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO tags (id, name) VALUES (?, ?)
            ON CONFLICT(name) DO UPDATE SET id = excluded.id
            """,
            (id, name),
        )

    async def get_tag_by_name(self, name: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM tags WHERE name = ?", (name,)) as cur:
            async for row in cur:
                return dict(row)
        return None

    async def count_synced_items_with_tag(self, tag_id: str) -> int:
        """Items from provider sources carrying the tag (their labels belong to the provider)."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT COUNT(*) FROM item_tags t JOIN items i ON i.id = t.item_id "
            "WHERE t.tag_id = ? AND i.source != 'local'",
            (tag_id,),
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def rename_tag(self, tag_id: str, new_name: str) -> None:
        async with self.transaction() as conn:
            await conn.execute("UPDATE tags SET name = ? WHERE id = ?", (new_name, tag_id))

    async def merge_tag(self, source_id: str, target_id: str) -> None:
        """Move every item of ``source_id`` onto ``target_id`` and delete ``source_id``."""
        async with self.transaction() as conn:
            await conn.execute(
                "UPDATE OR IGNORE item_tags SET tag_id = ? WHERE tag_id = ?", (target_id, source_id)
            )
            await conn.execute("DELETE FROM item_tags WHERE tag_id = ?", (source_id,))
            await conn.execute("DELETE FROM tags WHERE id = ?", (source_id,))

    async def delete_tag(self, tag_id: str) -> None:
        async with self.transaction() as conn:
            await conn.execute("DELETE FROM item_tags WHERE tag_id = ?", (tag_id,))
            await conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))

    async def list_tag_rows(self) -> list[dict[str, Any]]:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM tags ORDER BY name") as cur:
            return [dict(row) async for row in cur]

    async def source_map_for_ids(self, ids: list[str]) -> dict[str, str]:
        """Return {item_id: source} for the given ids only.

        Replaces the previous whole-table scan used purely to attach a source
        label to a handful of already-loaded rows (dashboard recent-activity).
        """
        if not ids:
            return {}
        conn = self._require_conn()
        placeholders = ",".join("?" * len(ids))
        async with conn.execute(
            f"SELECT id, source FROM items WHERE id IN ({placeholders})", ids
        ) as cur:
            return {str(r["id"]): str(r["source"]) async for r in cur}

    async def get_item_tag_ids(self, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT tag_id FROM item_tags WHERE item_id = ?", (item_id,)
        ) as cur:
            return [row["tag_id"] async for row in cur]

    async def get_tag_ids_for_items(self, item_ids: list[str]) -> dict[str, frozenset[str]]:
        """Return ``{item_id: tag_ids}`` for the given items; items without tags are omitted."""
        if not item_ids:
            return {}
        conn = self._require_conn()
        grouped: dict[str, set[str]] = {}
        for start in range(0, len(item_ids), 500):
            chunk = item_ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with conn.execute(
                f"SELECT item_id, tag_id FROM item_tags WHERE item_id IN ({placeholders})",
                chunk,
            ) as cur:
                async for row in cur:
                    grouped.setdefault(str(row["item_id"]), set()).add(str(row["tag_id"]))
        return {k: frozenset(v) for k, v in grouped.items()}

    async def find_item_ids_by_title(self, titles: list[str]) -> dict[str, list[str]]:
        """Map each title to the ids of live (non-archived, non-placeholder) items titled so.

        Matching is case-insensitive; keys are the lower-cased stored titles.
        """
        if not titles:
            return {}
        conn = self._require_conn()
        found: dict[str, list[str]] = {}
        for start in range(0, len(titles), 500):
            chunk = titles[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with conn.execute(
                "SELECT id, title FROM items WHERE archived = 0 AND is_placeholder = 0 "
                f"AND title COLLATE NOCASE IN ({placeholders}) ORDER BY created_at",
                chunk,
            ) as cur:
                async for row in cur:
                    found.setdefault(str(row["title"]).casefold(), []).append(str(row["id"]))
        return found

    async def add_item_tag(self, *, item_id: str, tag_id: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT OR IGNORE INTO item_tags (item_id, tag_id) VALUES (?, ?)",
            (item_id, tag_id),
        )

    async def remove_item_tag(self, *, item_id: str, tag_id: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM item_tags WHERE item_id = ? AND tag_id = ?",
            (item_id, tag_id),
        )

    async def add_dependency(
        self, *, blocker_id: str, blocked_id: str, origin: str = "user"
    ) -> None:
        if blocker_id == blocked_id:
            raise CycleError("item cannot block itself")
        if await self.has_dep_cycle(blocker_id=blocker_id, blocked_id=blocked_id):
            raise CycleError(f"dependency {blocker_id}->{blocked_id} would create cycle")
        conn = self._require_conn()
        await conn.execute(
            "INSERT OR IGNORE INTO dependencies (blocker_id, blocked_id, origin) VALUES (?, ?, ?)",
            (blocker_id, blocked_id, origin),
        )

    async def has_dep_cycle(self, *, blocker_id: str, blocked_id: str) -> bool:
        """True if adding `blocker_id -> blocked_id` would close a cycle."""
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
                "SELECT blocked_id FROM dependencies WHERE blocker_id = ?", (current,)
            ) as cur:
                stack.extend([row["blocked_id"] async for row in cur])
        return False

    async def remove_dependency(self, *, blocker_id: str, blocked_id: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM dependencies WHERE blocker_id = ? AND blocked_id = ?",
            (blocker_id, blocked_id),
        )

    async def list_blockers(self, *, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT blocker_id FROM dependencies WHERE blocked_id = ?", (item_id,)
        ) as cur:
            return [row["blocker_id"] async for row in cur]

    async def list_blocked_by(self, *, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT blocked_id FROM dependencies WHERE blocker_id = ?", (item_id,)
        ) as cur:
            return [row["blocked_id"] async for row in cur]

    async def add_link(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType,
        now: datetime,
        origin: str = "user",
    ) -> None:
        """Insert a link. Raises ValueError on self-link. Idempotent on duplicates."""
        if from_item_id == to_item_id:
            raise ValueError("cannot link an item to itself")
        conn = self._require_conn()
        await conn.execute(
            "INSERT OR IGNORE INTO item_links "
            "(from_item_id, to_item_id, link_type, created_at, origin) VALUES (?, ?, ?, ?, ?)",
            (from_item_id, to_item_id, link_type.value, now.isoformat(), origin),
        )

    async def remove_link(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType,
    ) -> bool:
        """Returns True if a row was deleted, False if no match."""
        conn = self._require_conn()
        cur = await conn.execute(
            "DELETE FROM item_links WHERE from_item_id = ? AND to_item_id = ? AND link_type = ?",
            (from_item_id, to_item_id, link_type.value),
        )
        try:
            return (cur.rowcount or 0) > 0
        finally:
            await cur.close()

    async def list_links_from(self, item_id: str) -> list[dict[str, str]]:
        """All outgoing links from item_id."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT to_item_id, link_type, created_at "
            "FROM item_links WHERE from_item_id = ? "
            "ORDER BY created_at ASC",
            (item_id,),
        ) as cur:
            return [dict(row) async for row in cur]

    async def list_links_to(self, item_id: str) -> list[dict[str, str]]:
        """All incoming links to item_id."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT from_item_id, link_type, created_at "
            "FROM item_links WHERE to_item_id = ? "
            "ORDER BY created_at ASC",
            (item_id,),
        ) as cur:
            return [dict(row) async for row in cur]

    # --- hierarchy, provider-owned edges, placeholders -----------------------

    async def set_item_parent(self, *, item_id: str, parent_id: str | None) -> None:
        """Point ``item_id`` at ``parent_id`` (None clears it). Callers validate cycles."""
        conn = self._require_conn()
        await conn.execute("UPDATE items SET parent_item_id = ? WHERE id = ?", (parent_id, item_id))

    async def list_child_rows(self, parent_id: str) -> list[dict[str, Any]]:
        """Direct children of ``parent_id``, placeholders included."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT * FROM items WHERE parent_item_id = ? ORDER BY created_at ASC", (parent_id,)
        ) as cur:
            return [dict(row) async for row in cur]

    async def ensure_placeholder(
        self,
        *,
        id: str,
        source: str,
        external_id: str,
        title: str,
        external_url: str | None,
    ) -> str:
        """Return the id of ``(source, external_id)``, creating a placeholder row if unsynced."""
        existing = await self.get_item_by_external(source=source, external_id=external_id)
        if existing is not None:
            return str(existing["id"])
        conn = self._require_conn()
        now = datetime.now(UTC).isoformat()
        await conn.execute(
            "INSERT INTO items (id, source, external_id, external_url, title, body, is_task, "
            "done, assigned_to_me, archived, created_at, updated_at, is_placeholder) "
            "VALUES (?, ?, ?, ?, ?, '', 0, 0, 0, 0, ?, ?, 1)",
            (id, source, external_id, external_url, title, now, now),
        )
        return id

    async def replace_origin_dependencies(
        self,
        *,
        item_id: str,
        blocker_ids: frozenset[str] | None,
        blocked_ids: frozenset[str] | None,
        origin: str,
    ) -> None:
        """Replace the dependency edges around ``item_id`` that ``origin`` owns.

        ``None`` for a side means the payload did not say, so that side is left untouched.
        Edges with a different origin (notably ``user``) are never touched. An edge that would
        close a cycle is skipped and logged rather than failing the sync.
        """
        async with self.transaction() as conn:
            if blocker_ids is not None:
                await conn.execute(
                    "DELETE FROM dependencies WHERE origin = ? AND blocked_id = ?",
                    (origin, item_id),
                )
            if blocked_ids is not None:
                await conn.execute(
                    "DELETE FROM dependencies WHERE origin = ? AND blocker_id = ?",
                    (origin, item_id),
                )
            edges = [(b, item_id) for b in blocker_ids or ()] + [
                (item_id, b) for b in blocked_ids or ()
            ]
            for blocker_id, blocked_id in edges:
                try:
                    await self.add_dependency(
                        blocker_id=blocker_id, blocked_id=blocked_id, origin=origin
                    )
                except CycleError:
                    logger.warning(
                        "provider_dependency_skipped_cycle",
                        extra={
                            "blocker_id": blocker_id,
                            "blocked_id": blocked_id,
                            "origin": origin,
                        },
                    )

    async def replace_origin_links(
        self,
        *,
        from_item_id: str,
        links: frozenset[tuple[str, LinkType]],
        origin: str,
        now: datetime,
    ) -> None:
        """Replace the outgoing links of ``from_item_id`` that ``origin`` owns."""
        async with self.transaction() as conn:
            await conn.execute(
                "DELETE FROM item_links WHERE origin = ? AND from_item_id = ?",
                (origin, from_item_id),
            )
            for to_id, link_type in links:
                if to_id != from_item_id:
                    await self.add_link(
                        from_item_id=from_item_id,
                        to_item_id=to_id,
                        link_type=link_type,
                        now=now,
                        origin=origin,
                    )

    async def load_link_pairs(self) -> list[tuple[str, str]]:
        """Every ``(from_item_id, to_item_id)`` cross-link, any type."""
        conn = self._require_conn()
        async with conn.execute("SELECT from_item_id, to_item_id FROM item_links") as cur:
            return [(str(r["from_item_id"]), str(r["to_item_id"])) async for r in cur]

    async def load_relationship_rows(
        self,
    ) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
        """Every non-archived item row (placeholders included) and every dependency edge."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id, source, external_id, external_url, title, done, due_at, archived, "
            "parent_item_id, is_placeholder FROM items WHERE archived = 0"
        ) as cur:
            items = [dict(row) async for row in cur]
        async with conn.execute("SELECT blocker_id, blocked_id FROM dependencies") as cur:
            edges = [(str(row["blocker_id"]), str(row["blocked_id"])) async for row in cur]
        return items, edges

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[aiosqlite.Connection]:
        """Yield the open aiosqlite connection; does not close it on exit."""
        yield self._require_conn()


__all__ = ["UnifiedCache"]
