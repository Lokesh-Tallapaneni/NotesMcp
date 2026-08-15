from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from notesmcp.adapters._sqlite_cache import PerBackendSqliteCache
from notesmcp.adapters.todoist._mapping import ItemState


class _Cache(PerBackendSqliteCache):
    """Async aiosqlite-backed local cache for the Todoist adapter."""

    _BACKEND: ClassVar[str] = "todoist"
    _MIGRATIONS_DIR: ClassVar[Path] = Path(__file__).parent / "migrations"
    _TABLE_PREFIX: ClassVar[str] = "td"
    _DEPS_TABLE: ClassVar[str] = "td_dependencies"
    _FTS_TABLE: ClassVar[str] = "td_items_fts"
    _PROJECTS_TABLE: ClassVar[str | None] = "td_projects"
    _LOCAL_ONLY_FIELDS: ClassVar[tuple[str, ...]] = ("snoozed_until", "archived")

    def _done_predicate(self, value: bool) -> tuple[str, Any]:
        return ("state = ?", ItemState.CLOSED.value if value else ItemState.OPEN.value)

    def _ready_blocker_predicate(self) -> str:
        return f"(b.state = '{ItemState.OPEN.value}' OR b.archived = 1)"

    # Items ---------------------------------------------------------------
    async def upsert_item(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO td_items
              (id, td_id, title, body, state, closed_at, due_at, snoozed_until,
               project_id, priority, created_at, updated_at, archived)
            VALUES (:id, :td_id, :title, :body, :state, :closed_at, :due_at,
                    :snoozed_until, :project_id, :priority, :created_at, :updated_at, :archived)
            ON CONFLICT(id) DO UPDATE SET
              td_id=excluded.td_id, title=excluded.title, body=excluded.body,
              state=excluded.state, closed_at=excluded.closed_at,
              due_at=excluded.due_at, snoozed_until=excluded.snoozed_until,
              project_id=excluded.project_id, priority=excluded.priority,
              created_at=excluded.created_at, updated_at=excluded.updated_at,
              archived=excluded.archived
            """,
            row,
        )

    # get_item_row / set_item_archived hoisted to PerBackendSqliteCache (F5)

    async def get_item_id_by_external_id(self, external_id: str) -> str | None:
        """Return the local item id for a Todoist item id, or None. F6."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM td_items WHERE td_id = ?", (external_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def delete_item(self, item_id: str) -> None:
        conn = self._require_conn()
        await conn.execute("DELETE FROM td_items WHERE id = ?", (item_id,))

    # Projects ------------------------------------------------------------
    async def upsert_project(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO td_projects
              (id, td_id, name, parent_id, archived, created_at, updated_at)
            VALUES (:id, :td_id, :name, :parent_id, :archived, :created_at, :updated_at)
            ON CONFLICT(id) DO UPDATE SET
              td_id=excluded.td_id, name=excluded.name, parent_id=excluded.parent_id,
              archived=excluded.archived, updated_at=excluded.updated_at
            """,
            row,
        )

    async def get_project_id_by_external_id(self, external_id: str) -> str | None:
        """Return the local project id for a Todoist project id, or None. F6."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM td_projects WHERE td_id = ?", (external_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_project_td_id(self, project_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT td_id FROM td_projects WHERE id = ?", (project_id,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    # Tags ----------------------------------------------------------------
    async def upsert_tag(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO td_tags (id, td_id, name)
            VALUES (:id, :td_id, :name)
            ON CONFLICT(id) DO UPDATE SET td_id=excluded.td_id, name=excluded.name
            """,
            row,
        )

    # get_tag_id_by_name / get_tag_name / set_item_tag_ids / get_item_tag_ids
    # hoisted to PerBackendSqliteCache (F5).

    # Dependencies --------------------------------------------------------
    async def add_dependency(
        self, blocker_id: str, blocked_id: str, *, source: str = "user"
    ) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT OR IGNORE INTO td_dependencies(blocker_id, blocked_id, source) "
            "VALUES (?, ?, ?)",
            (blocker_id, blocked_id, source),
        )

    async def remove_subtask_dependencies(self, blocked_id: str) -> None:
        """Delete only source='subtask' rows for this blocked item."""
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM td_dependencies WHERE blocked_id = ? AND source = 'subtask'",
            (blocked_id,),
        )

    # list_project_rows / list_tag_rows / get_sync_state / set_sync_state
    # hoisted to PerBackendSqliteCache (F5). The previous drift on the
    # todoist copy (`VALUES(?, ?)` without a space) is gone — one impl now.
