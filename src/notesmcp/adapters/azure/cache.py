from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from notesmcp.adapters._sqlite_cache import PerBackendSqliteCache


class _Cache(PerBackendSqliteCache):
    """Async aiosqlite-backed local cache for the Azure DevOps adapter."""

    _BACKEND: ClassVar[str] = "azure"
    _MIGRATIONS_DIR: ClassVar[Path] = Path(__file__).parent / "migrations"
    _TABLE_PREFIX: ClassVar[str] = "az"
    _DEPS_TABLE: ClassVar[str] = "az_dependencies"
    _FTS_TABLE: ClassVar[str] = "az_items_fts"
    _PROJECTS_TABLE: ClassVar[str | None] = "az_projects"
    _LOCAL_ONLY_FIELDS: ClassVar[tuple[str, ...]] = ("due_at", "snoozed_until", "archived")

    # Items ---------------------------------------------------------------
    async def upsert_item(self, row: dict[str, Any]) -> None:
        """Insert or replace an item row. row must include every column."""
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO az_items
              (id, az_id, title, body, state, done, closed_at, due_at, snoozed_until,
               project_id, created_at, updated_at, archived)
            VALUES (:id, :az_id, :title, :body, :state, :done, :closed_at, :due_at,
                    :snoozed_until, :project_id, :created_at, :updated_at, :archived)
            ON CONFLICT(id) DO UPDATE SET
              az_id=excluded.az_id, title=excluded.title, body=excluded.body,
              state=excluded.state, done=excluded.done,
              closed_at=excluded.closed_at, due_at=excluded.due_at,
              snoozed_until=excluded.snoozed_until, project_id=excluded.project_id,
              created_at=excluded.created_at, updated_at=excluded.updated_at,
              archived=excluded.archived
            """,
            row,
        )

    async def get_item_row(self, item_id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM az_items WHERE id = ?", (item_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def get_item_id_by_az_id(self, az_id: int) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT id FROM az_items WHERE az_id = ?", (az_id,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_item_archived(self, item_id: str, archived: bool) -> None:
        conn = self._require_conn()
        await conn.execute(
            "UPDATE az_items SET archived = ?, updated_at = ? WHERE id = ?",
            (1 if archived else 0, datetime.now(UTC).isoformat(), item_id),
        )

    async def delete_item(self, item_id: str) -> None:
        conn = self._require_conn()
        await conn.execute("DELETE FROM az_items WHERE id = ?", (item_id,))

    # Projects ------------------------------------------------------------
    async def upsert_project(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO az_projects
              (id, az_node_id, az_path, name, parent_id, archived, created_at, updated_at)
            VALUES
              (:id, :az_node_id, :az_path, :name, :parent_id, :archived, :created_at, :updated_at)
            ON CONFLICT(id) DO UPDATE SET
              az_node_id=excluded.az_node_id, az_path=excluded.az_path,
              name=excluded.name, parent_id=excluded.parent_id,
              archived=excluded.archived, updated_at=excluded.updated_at
            """,
            row,
        )

    async def get_project_id_by_az_node_id(self, az_node_id: int) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM az_projects WHERE az_node_id = ?", (az_node_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_project_az_path(self, project_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT az_path FROM az_projects WHERE id = ?", (project_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_project_az_node_id(self, project_id: str) -> int | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT az_node_id FROM az_projects WHERE id = ?", (project_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    # Tags ----------------------------------------------------------------
    async def upsert_tag(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO az_tags (id, name)
            VALUES (:id, :name)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name
            """,
            row,
        )

    async def get_tag_id_by_name(self, name: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT id FROM az_tags WHERE name = ?", (name,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_tag_name(self, tag_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT name FROM az_tags WHERE id = ?", (tag_id,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    # Item-tag membership -------------------------------------------------
    async def set_item_tag_ids(self, item_id: str, tag_ids: set[str]) -> None:
        """Replace the full tag set for an item."""
        conn = self._require_conn()
        await conn.execute("DELETE FROM az_item_tags WHERE item_id = ?", (item_id,))
        await conn.executemany(
            "INSERT INTO az_item_tags(item_id, tag_id) VALUES (?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

    async def get_item_tag_ids(self, item_id: str) -> frozenset[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT tag_id FROM az_item_tags WHERE item_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return frozenset(r[0] for r in rows)

    # Reads ---------------------------------------------------------------
    async def list_project_rows(self, include_archived: bool = False) -> list[dict[str, Any]]:
        conn = self._require_conn()
        sql = "SELECT * FROM az_projects"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY LOWER(name)"
        async with conn.execute(sql) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def list_tag_rows(self) -> list[dict[str, Any]]:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM az_tags ORDER BY name") as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # Sync state ----------------------------------------------------------
    async def get_sync_state(self, key: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT value FROM az_sync_state WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_sync_state(self, key: str, value: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO az_sync_state(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
