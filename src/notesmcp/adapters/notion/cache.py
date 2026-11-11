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

    async def get_item_id_by_external_id(self, external_id: str) -> str | None:
        """Return the local item id for a Notion page id, or None."""
        conn = self._require_conn()
        async with conn.execute("SELECT id FROM nt_items WHERE nt_id = ?", (external_id,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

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
