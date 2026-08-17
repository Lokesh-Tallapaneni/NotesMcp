from __future__ import annotations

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

    # get_item_row / set_item_archived hoisted to PerBackendSqliteCache (F5)

    async def get_item_id_by_external_id(self, external_id: str) -> str | None:
        """Return the local item id for an Azure DevOps work-item id, or None.

        F6: uniform name across every per-backend cache; azure coerces the
        wire-format string to the schema's INTEGER column.
        """
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM az_items WHERE az_id = ?", (int(external_id),)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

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

    async def get_project_id_by_external_id(self, external_id: str) -> str | None:
        """Return the local project id for an Azure DevOps node id, or None. F6."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM az_projects WHERE az_node_id = ?", (int(external_id),)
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

    # get_tag_id_by_name / get_tag_name / set_item_tag_ids / get_item_tag_ids
    # / list_project_rows / list_tag_rows / get_sync_state / set_sync_state
    # all hoisted to PerBackendSqliteCache (F5).
