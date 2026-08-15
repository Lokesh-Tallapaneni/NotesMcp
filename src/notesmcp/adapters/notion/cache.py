from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from notesmcp.adapters._sqlite_cache import PerBackendSqliteCache


class _Cache(PerBackendSqliteCache):
    """Async aiosqlite-backed local cache for the Notion adapter."""

    _BACKEND: ClassVar[str] = "notion"
    _MIGRATIONS_DIR: ClassVar[Path] = Path(__file__).parent / "migrations"
    _TABLE_PREFIX: ClassVar[str] = "nt"
    _DEPS_TABLE: ClassVar[str] = "nt_dependencies"
    _FTS_TABLE: ClassVar[str] = "nt_items_fts"
    _PROJECTS_TABLE: ClassVar[str | None] = "nt_projects"
    _LOCAL_ONLY_FIELDS: ClassVar[tuple[str, ...]] = ("snoozed_until",)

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

    # get_item_row / set_item_archived hoisted to PerBackendSqliteCache (F5)

    async def get_item_id_by_external_id(self, external_id: str) -> str | None:
        """Return the local item id for a Notion page id, or None. F6."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM nt_items WHERE nt_id = ?", (external_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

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
        async with conn.execute("SELECT id FROM nt_projects WHERE name = ?", (name,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    # list_project_rows hoisted to PerBackendSqliteCache (F5)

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

    # get_tag_id_by_name / get_tag_name / list_tag_rows / set_item_tag_ids
    # / get_item_tag_ids / get_sync_state / set_sync_state hoisted (F5).
