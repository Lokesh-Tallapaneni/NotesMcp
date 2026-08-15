from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from notesmcp.adapters._sqlite_cache import PerBackendSqliteCache
from notesmcp.adapters.github._constants import IssueState


class _Cache(PerBackendSqliteCache):
    """Async aiosqlite-backed local cache for the GitHub adapter."""

    _BACKEND: ClassVar[str] = "github"
    _MIGRATIONS_DIR: ClassVar[Path] = Path(__file__).parent / "migrations"
    _TABLE_PREFIX: ClassVar[str] = "gh"
    _DEPS_TABLE: ClassVar[str] = "gh_dependencies"
    _FTS_TABLE: ClassVar[str] = "gh_items_fts"
    _PROJECTS_TABLE: ClassVar[str | None] = "gh_projects"
    _LOCAL_ONLY_FIELDS: ClassVar[tuple[str, ...]] = ("due_at", "snoozed_until", "archived")

    def _done_predicate(self, value: bool) -> tuple[str, Any]:
        return ("state = ?", IssueState.CLOSED.value if value else IssueState.OPEN.value)

    def _ready_blocker_predicate(self) -> str:
        return f"(b.state = '{IssueState.OPEN.value}' OR b.archived = 1)"

    # Items ---------------------------------------------------------------
    async def upsert_item(self, row: dict[str, Any]) -> None:
        """Insert or replace an item row. row must include every column."""
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO gh_items
              (id, gh_number, title, body, state, closed_at, due_at, snoozed_until,
               project_id, created_at, updated_at, archived, etag)
            VALUES (:id, :gh_number, :title, :body, :state, :closed_at, :due_at,
                    :snoozed_until, :project_id, :created_at, :updated_at, :archived, :etag)
            ON CONFLICT(id) DO UPDATE SET
              gh_number=excluded.gh_number, title=excluded.title, body=excluded.body,
              state=excluded.state, closed_at=excluded.closed_at,
              due_at=excluded.due_at, snoozed_until=excluded.snoozed_until,
              project_id=excluded.project_id, created_at=excluded.created_at,
              updated_at=excluded.updated_at, archived=excluded.archived,
              etag=excluded.etag
            """,
            row,
        )

    # get_item_row / set_item_archived hoisted to PerBackendSqliteCache (F5)

    async def get_item_id_by_external_id(self, external_id: str) -> str | None:
        """Return the local item id for a GitHub issue number, or None. F6."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM gh_items WHERE gh_number = ?", (int(external_id),)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    # Projects ------------------------------------------------------------
    async def upsert_project(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO gh_projects
              (id, gh_milestone_id, name, parent_id, archived, created_at, updated_at)
            VALUES
              (:id, :gh_milestone_id, :name, :parent_id, :archived, :created_at, :updated_at)
            ON CONFLICT(id) DO UPDATE SET
              gh_milestone_id=excluded.gh_milestone_id, name=excluded.name,
              parent_id=excluded.parent_id,
              archived=excluded.archived, updated_at=excluded.updated_at
            """,
            row,
        )

    async def get_project_id_by_external_id(self, external_id: str) -> str | None:
        """Return the local project id for a GitHub milestone id, or None. F6."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM gh_projects WHERE gh_milestone_id = ?", (int(external_id),)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_project_gh_id(self, project_id: str) -> int | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT gh_milestone_id FROM gh_projects WHERE id = ?", (project_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    # Tags ----------------------------------------------------------------
    async def upsert_tag(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO gh_tags (id, gh_label_id, name)
            VALUES (:id, :gh_label_id, :name)
            ON CONFLICT(id) DO UPDATE SET
              gh_label_id=excluded.gh_label_id, name=excluded.name
            """,
            row,
        )

    # get_tag_id_by_name / get_tag_name / set_item_tag_ids hoisted (F5)

    async def add_item_tags(self, item_id: str, tag_ids: set[str]) -> None:
        conn = self._require_conn()
        await conn.executemany(
            "INSERT OR IGNORE INTO gh_item_tags(item_id, tag_id) VALUES (?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

    async def remove_item_tags(self, item_id: str, tag_ids: set[str]) -> None:
        conn = self._require_conn()
        if not tag_ids:
            return
        placeholders = ",".join("?" * len(tag_ids))
        await conn.execute(
            f"DELETE FROM gh_item_tags WHERE item_id = ? AND tag_id IN ({placeholders})",
            (item_id, *tag_ids),
        )

    # get_item_tag_ids / list_project_rows / list_tag_rows / get_sync_state
    # / set_sync_state hoisted to PerBackendSqliteCache (F5).
