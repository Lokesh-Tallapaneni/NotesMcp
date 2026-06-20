from __future__ import annotations

from datetime import UTC, datetime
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

    async def get_item_row(self, item_id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM gh_items WHERE id = ?", (item_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def get_item_id_by_gh_number(self, gh_number: int) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT id FROM gh_items WHERE gh_number = ?", (gh_number,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_item_archived(self, item_id: str, archived: bool) -> None:
        conn = self._require_conn()
        await conn.execute(
            "UPDATE gh_items SET archived = ?, updated_at = ? WHERE id = ?",
            (1 if archived else 0, datetime.now(UTC).isoformat(), item_id),
        )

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

    async def get_project_id_by_gh_milestone_id(self, gh_id: int) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM gh_projects WHERE gh_milestone_id = ?", (gh_id,)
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

    async def get_tag_id_by_name(self, name: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT id FROM gh_tags WHERE name = ?", (name,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_tag_name(self, tag_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT name FROM gh_tags WHERE id = ?", (tag_id,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_item_tag_ids(self, item_id: str, tag_ids: set[str]) -> None:
        """Replace the full tag set for an item."""
        conn = self._require_conn()
        await conn.execute("DELETE FROM gh_item_tags WHERE item_id = ?", (item_id,))
        await conn.executemany(
            "INSERT INTO gh_item_tags(item_id, tag_id) VALUES (?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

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

    async def get_item_tag_ids(self, item_id: str) -> frozenset[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT tag_id FROM gh_item_tags WHERE item_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return frozenset(r[0] for r in rows)

    # Reads ---------------------------------------------------------------
    async def list_project_rows(self, include_archived: bool = False) -> list[dict[str, Any]]:
        conn = self._require_conn()
        sql = "SELECT * FROM gh_projects"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY LOWER(name)"
        async with conn.execute(sql) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def list_tag_rows(self) -> list[dict[str, Any]]:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM gh_tags ORDER BY name") as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # Sync state ----------------------------------------------------------
    async def get_sync_state(self, key: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute("SELECT value FROM gh_sync_state WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_sync_state(self, key: str, value: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO gh_sync_state(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
