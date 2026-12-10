"""Project targets and the status updates posted on a project."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import in_fence
from notesmcp.core.ulid import new_ulid

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


class ProjectUpdatesMixin(CacheHost):
    """Per-project target date and update log."""

    @writes
    async def set_project_target(self, project_id: str, target_at: datetime | None) -> None:
        """Set the project's target date; ``None`` clears it."""
        conn = self._require_conn()
        if target_at is None:
            await conn.execute("DELETE FROM project_targets WHERE project_id = ?", (project_id,))
            return
        await conn.execute(
            "INSERT INTO project_targets (project_id, target_at) VALUES (?, ?) "
            "ON CONFLICT(project_id) DO UPDATE SET target_at = excluded.target_at",
            (project_id, target_at.isoformat()),
        )

    async def get_project_target(self, project_id: str) -> str | None:
        if not in_fence(self._fence, project_id):
            return None
        conn = self._require_conn()
        async with conn.execute(
            "SELECT target_at FROM project_targets WHERE project_id = ?", (project_id,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["target_at"]) if row else None

    @writes
    async def add_project_update(
        self, project_id: str, *, author: str, body: str, health: str | None
    ) -> dict[str, Any]:
        """Append an update to the project's log."""
        conn = self._require_conn()
        update = {
            "id": new_ulid(),
            "project_id": project_id,
            "author": author,
            "body": body,
            "health": health,
            "created_at": datetime.now(UTC).isoformat(),
        }
        await conn.execute(
            "INSERT INTO project_updates (id, project_id, author, body, health, created_at) "
            "VALUES (:id, :project_id, :author, :body, :health, :created_at)",
            update,
        )
        return update

    async def get_reported_health(self) -> dict[str, str]:
        """``{project_id: health}`` from each project's newest update that set one."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT project_id, health FROM ("
            " SELECT project_id, health, ROW_NUMBER() OVER ("
            "  PARTITION BY project_id ORDER BY created_at DESC, id DESC) AS newest"
            " FROM project_updates WHERE health IS NOT NULL"
            ") WHERE newest = 1"
        ) as cur:
            return {
                str(r["project_id"]): str(r["health"])
                async for r in cur
                if in_fence(self._fence, r["project_id"])
            }

    async def list_all_project_updates(self) -> list[dict[str, Any]]:
        """Every project's updates, oldest first (for the export)."""
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM project_updates ORDER BY created_at, id") as cur:
            return [dict(r) async for r in cur]

    async def list_project_updates(
        self, project_id: str, *, limit: int = 50, before: tuple[str, str] | None = None
    ) -> list[dict[str, Any]]:
        """The project's updates, newest first; below ``(created_at, id)`` when given."""
        if not in_fence(self._fence, project_id):
            return []
        conn = self._require_conn()
        below, params = ("AND (created_at, id) < (?, ?) ", list(before)) if before else ("", [])
        async with conn.execute(
            f"SELECT * FROM project_updates WHERE project_id = ? {below}"
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (project_id, *params, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    async def list_project_targets(self) -> list[dict[str, Any]]:
        """Every project's target date (for the export)."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT project_id, target_at FROM project_targets ORDER BY project_id"
        ) as cur:
            return [dict(r) async for r in cur]
