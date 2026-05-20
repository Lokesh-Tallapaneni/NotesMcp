from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from notesmcp.core.errors import AdapterError

_BACKEND = "notion"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class _Cache:
    """Async aiosqlite-backed local cache for the Notion adapter."""

    def __init__(self, *, path: Path) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None

    async def open(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(self._path, isolation_level=None)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute("PRAGMA synchronous=NORMAL")
        self._conn = conn

    async def close(self) -> None:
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
        for migration in sorted(_MIGRATIONS_DIR.glob("*.sql")):
            version = int(migration.stem.split("_", 1)[0])
            if version in applied:
                continue
            sql = migration.read_text(encoding="utf-8")
            try:
                await conn.executescript(sql)
                await conn.execute(
                    "INSERT INTO _schema_version(version, applied_at) VALUES (?, ?)",
                    (version, datetime.now(UTC).isoformat()),
                )
            except sqlite3.Error as e:
                raise AdapterError(
                    backend=_BACKEND, message=f"migration {version} failed: {e}"
                ) from e

    async def schema_versions(self) -> list[int]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT version FROM _schema_version ORDER BY version"
        ) as cur:
            return [row[0] async for row in cur]

    def _require_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise AdapterError(backend=_BACKEND, message="cache not opened")
        return self._conn

    # Items ---------------------------------------------------------------
    async def upsert_item(self, row: dict[str, Any]) -> None:
        """Insert or replace an item row. row must include every column."""
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO nt_items
              (id, nt_id, title, body, done, done_at, due_at, snoozed_until,
               project_id, created_at, updated_at, archived)
            VALUES (:id, :nt_id, :title, :body, :done, :done_at, :due_at,
                    :snoozed_until, :project_id, :created_at, :updated_at, :archived)
            ON CONFLICT(id) DO UPDATE SET
              nt_id=excluded.nt_id, title=excluded.title, body=excluded.body,
              done=excluded.done, done_at=excluded.done_at,
              due_at=excluded.due_at, snoozed_until=excluded.snoozed_until,
              project_id=excluded.project_id,
              created_at=excluded.created_at, updated_at=excluded.updated_at,
              archived=excluded.archived
            """,
            row,
        )

    async def get_item_row(self, item_id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT * FROM nt_items WHERE id = ?", (item_id,)
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def get_item_id_by_nt_id(self, nt_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM nt_items WHERE nt_id = ?", (nt_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_item_archived(self, item_id: str, archived: bool) -> None:
        conn = self._require_conn()
        await conn.execute(
            "UPDATE nt_items SET archived = ?, updated_at = ? WHERE id = ?",
            (1 if archived else 0, datetime.now(UTC).isoformat(), item_id),
        )

    async def delete_item(self, item_id: str) -> None:
        conn = self._require_conn()
        await conn.execute("DELETE FROM nt_items WHERE id = ?", (item_id,))

    # Projects ------------------------------------------------------------
    async def upsert_project(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO nt_projects
              (id, name, parent_id, archived, created_at, updated_at)
            VALUES
              (:id, :name, :parent_id, :archived, :created_at, :updated_at)
            ON CONFLICT(id) DO UPDATE SET
              name=excluded.name, parent_id=excluded.parent_id,
              archived=excluded.archived, updated_at=excluded.updated_at
            """,
            row,
        )

    async def get_project_id_by_name(self, name: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM nt_projects WHERE name = ?", (name,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def list_project_rows(self, include_archived: bool = False) -> list[dict[str, Any]]:
        conn = self._require_conn()
        sql = "SELECT * FROM nt_projects"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY LOWER(name)"
        async with conn.execute(sql) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # Tags ----------------------------------------------------------------
    async def upsert_tag(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO nt_tags (id, name)
            VALUES (:id, :name)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name
            """,
            row,
        )

    async def get_tag_id_by_name(self, name: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM nt_tags WHERE name = ?", (name,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_tag_name(self, tag_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT name FROM nt_tags WHERE id = ?", (tag_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def list_tag_rows(self) -> list[dict[str, Any]]:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM nt_tags ORDER BY name") as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # Item-tag membership -------------------------------------------------
    async def set_item_tag_ids(self, item_id: str, tag_ids: set[str]) -> None:
        """Replace the full tag set for an item."""
        conn = self._require_conn()
        await conn.execute("DELETE FROM nt_item_tags WHERE item_id = ?", (item_id,))
        await conn.executemany(
            "INSERT INTO nt_item_tags(item_id, tag_id) VALUES (?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

    async def get_item_tag_ids(self, item_id: str) -> frozenset[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT tag_id FROM nt_item_tags WHERE item_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return frozenset(r[0] for r in rows)

    # Dependencies (local-only) -------------------------------------------
    async def add_dependency(self, blocker_id: str, blocked_id: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT OR IGNORE INTO nt_dependencies(blocker_id, blocked_id) VALUES (?, ?)",
            (blocker_id, blocked_id),
        )

    async def remove_dependency(self, blocker_id: str, blocked_id: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM nt_dependencies WHERE blocker_id = ? AND blocked_id = ?",
            (blocker_id, blocked_id),
        )

    async def list_blockers(self, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT blocker_id FROM nt_dependencies WHERE blocked_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return sorted(r[0] for r in rows)

    async def list_blocked_by(self, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT blocked_id FROM nt_dependencies WHERE blocker_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return sorted(r[0] for r in rows)

    async def has_dep_cycle(self, blocker_id: str, blocked_id: str) -> bool:
        """Check if adding blocker→blocked would create a cycle."""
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
                "SELECT blocked_id FROM nt_dependencies WHERE blocker_id = ?", (current,)
            ) as cur:
                rows = await cur.fetchall()
            stack.extend(r[0] for r in rows)
        return False

    # Reads ---------------------------------------------------------------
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
        order_by: str = "updated",
        order: str = "desc",
    ) -> list[dict[str, Any]]:
        if is_task is False:
            return []
        conn = self._require_conn()
        sql: list[str] = [
            "SELECT nt_items.*, COALESCE(GROUP_CONCAT(nt_item_tags.tag_id), '') AS tag_ids_csv "
            "FROM nt_items",
            "LEFT JOIN nt_item_tags ON nt_item_tags.item_id = nt_items.id",
        ]
        params: list[Any] = []
        wheres: list[str] = []

        if not include_archived:
            wheres.append("nt_items.archived = 0")
        if not include_snoozed:
            wheres.append("(nt_items.snoozed_until IS NULL OR nt_items.snoozed_until <= ?)")
            params.append(datetime.now(UTC).isoformat())
        if project_id is not None:
            wheres.append("nt_items.project_id = ?")
            params.append(project_id)
        if done is not None:
            wheres.append("nt_items.done = ?")
            params.append(int(done))
        if due_before is not None:
            wheres.append("nt_items.due_at < ?")
            params.append(due_before)
        if due_after is not None:
            wheres.append("nt_items.due_at >= ?")
            params.append(due_after)
        if tag_ids:
            placeholders = ",".join("?" * len(tag_ids))
            wheres.append(
                f"nt_items.id IN ("
                f"SELECT item_id FROM nt_item_tags WHERE tag_id IN ({placeholders}) "
                f"GROUP BY item_id HAVING COUNT(DISTINCT tag_id) = ?)"
            )
            params.extend(list(tag_ids))
            params.append(len(tag_ids))
        if ready_only:
            wheres.append(
                "NOT EXISTS (SELECT 1 FROM nt_dependencies d JOIN nt_items b "
                "ON b.id = d.blocker_id WHERE d.blocked_id = nt_items.id "
                "AND (b.done = 0 OR b.archived = 1))"
            )
        if wheres:
            sql.append("WHERE " + " AND ".join(wheres))
        sql.append("GROUP BY nt_items.id")
        order_col = {"created": "created_at", "updated": "updated_at",
                     "due": "due_at", "title": "title"}[order_by]
        sql.append(f"ORDER BY nt_items.{order_col} {'DESC' if order == 'desc' else 'ASC'}")
        sql.append("LIMIT ? OFFSET ?")
        params.extend([limit, offset])

        async with conn.execute(" ".join(sql), params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def search_item_rows(self, text: str, limit: int = 50) -> list[dict[str, Any]]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT nt_items.*, "
            "COALESCE(GROUP_CONCAT(nt_item_tags.tag_id), '') AS tag_ids_csv "
            "FROM nt_items_fts JOIN nt_items ON nt_items.rowid = nt_items_fts.rowid "
            "LEFT JOIN nt_item_tags ON nt_item_tags.item_id = nt_items.id "
            "WHERE nt_items_fts MATCH ? AND nt_items.archived = 0 "
            "GROUP BY nt_items.id ORDER BY rank LIMIT ?",
            (text, limit),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # Sync state ----------------------------------------------------------
    async def get_sync_state(self, key: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT value FROM nt_sync_state WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_sync_state(self, key: str, value: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO nt_sync_state(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
