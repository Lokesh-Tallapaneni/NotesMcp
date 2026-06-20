from __future__ import annotations

from datetime import UTC, datetime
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

    async def get_item_row(self, item_id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM td_items WHERE id = ?", (item_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def get_item_id_by_td_id(self, td_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT id FROM td_items WHERE td_id = ?", (td_id,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_item_archived(self, item_id: str, archived: bool) -> None:
        conn = self._require_conn()
        await conn.execute(
            "UPDATE td_items SET archived = ?, updated_at = ? WHERE id = ?",
            (1 if archived else 0, datetime.now(UTC).isoformat(), item_id),
        )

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

    async def get_project_id_by_td_id(self, td_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT id FROM td_projects WHERE td_id = ?", (td_id,)) as cur:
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

    async def get_tag_id_by_name(self, name: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT id FROM td_tags WHERE name = ?", (name,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_tag_name(self, tag_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT name FROM td_tags WHERE id = ?", (tag_id,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    # Item-tag membership -------------------------------------------------
    async def set_item_tag_ids(self, item_id: str, tag_ids: set[str]) -> None:
        """Replace the full tag set for an item."""
        conn = self._require_conn()
        await conn.execute("DELETE FROM td_item_tags WHERE item_id = ?", (item_id,))
        await conn.executemany(
            "INSERT INTO td_item_tags(item_id, tag_id) VALUES (?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

    async def get_item_tag_ids(self, item_id: str) -> frozenset[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT tag_id FROM td_item_tags WHERE item_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return frozenset(r[0] for r in rows)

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

    # Filtered reads ------------------------------------------------------
    async def list_project_rows(self, include_archived: bool = False) -> list[dict[str, Any]]:
        conn = self._require_conn()
        sql = "SELECT * FROM td_projects"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY LOWER(name)"
        async with conn.execute(sql) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def list_tag_rows(self) -> list[dict[str, Any]]:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM td_tags ORDER BY name") as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # Sync state ----------------------------------------------------------
    async def get_sync_state(self, key: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT value FROM td_sync_state WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_sync_state(self, key: str, value: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO td_sync_state(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
