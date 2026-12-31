"""Project targets, stars and the status updates posted on a project."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import fence_sql, in_fence
from notesmcp.core.ulid import new_ulid

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


class ProjectUpdatesMixin(CacheHost):
    """Per-project target date, star and update log."""

    @writes
    async def set_project_star(self, project_id: str, starred: bool) -> None:
        """Star or unstar a project; starring again keeps its place in the starred order."""
        db = self._db
        if not starred:
            await db.execute("DELETE FROM project_stars WHERE project_id = ?", (project_id,))
            return
        async with db.query("SELECT MAX(starred_at) AS last FROM project_stars") as cur:
            row = await cur.fetchone()
        now = datetime.now(UTC)
        # A clock can read the same for two stars in a row, which would lose their order.
        if row is not None and row["last"] is not None:
            now = max(now, datetime.fromisoformat(str(row["last"])) + timedelta(microseconds=1))
        await db.execute(
            "INSERT INTO project_stars (project_id, starred_at) VALUES (?, ?) "
            "ON CONFLICT(project_id) DO NOTHING",
            (project_id, now.isoformat(timespec="microseconds")),
        )

    async def list_starred_project_ids(self) -> list[str]:
        """The starred projects this caller may see, in the order they were starred."""
        db = self._db
        async with db.query(
            "SELECT project_id FROM project_stars ORDER BY starred_at, project_id"
        ) as cur:
            ids = [str(r["project_id"]) async for r in cur]
        return [pid for pid in ids if in_fence(self._fence, pid)]

    async def list_project_stars(self) -> list[dict[str, Any]]:
        """Every star (for the export)."""
        db = self._db
        async with db.query(
            "SELECT project_id, starred_at FROM project_stars ORDER BY starred_at, project_id"
        ) as cur:
            return [dict(r) async for r in cur]

    @writes
    async def set_project_target(self, project_id: str, target_at: datetime | None) -> None:
        """Set the project's target date; ``None`` clears it."""
        db = self._db
        if target_at is None:
            await db.execute("DELETE FROM project_targets WHERE project_id = ?", (project_id,))
            return
        await db.execute(
            "INSERT INTO project_targets (project_id, target_at) VALUES (?, ?) "
            "ON CONFLICT(project_id) DO UPDATE SET target_at = excluded.target_at",
            (project_id, target_at.isoformat()),
        )

    async def get_project_target(self, project_id: str) -> str | None:
        if not in_fence(self._fence, project_id):
            return None
        db = self._db
        async with db.query(
            "SELECT target_at FROM project_targets WHERE project_id = ?", (project_id,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["target_at"]) if row else None

    @writes
    async def add_project_update(
        self, project_id: str, *, author: str, body: str, health: str | None
    ) -> dict[str, Any]:
        """Append an update to the project's log."""
        db = self._db
        update = {
            "id": new_ulid(),
            "project_id": project_id,
            "author": author,
            "body": body,
            "health": health,
            "created_at": datetime.now(UTC).isoformat(),
        }
        await db.execute(
            "INSERT INTO project_updates (id, project_id, author, body, health, created_at) "
            "VALUES (:id, :project_id, :author, :body, :health, :created_at)",
            update,
        )
        return update

    async def get_reported_health(self) -> dict[str, str]:
        """``{project_id: health}`` from each project's newest update that set one."""
        db = self._db
        async with db.query(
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
        db = self._db
        async with db.query("SELECT * FROM project_updates ORDER BY created_at, id") as cur:
            return [dict(r) async for r in cur]

    async def list_project_updates(
        self, project_id: str, *, limit: int = 50, before: tuple[str, str] | None = None
    ) -> list[dict[str, Any]]:
        """The project's updates, newest first; below ``(created_at, id)`` when given."""
        if not in_fence(self._fence, project_id):
            return []
        db = self._db
        below, params = ("AND (created_at, id) < (?, ?) ", list(before)) if before else ("", [])
        async with db.query(
            f"SELECT * FROM project_updates WHERE project_id = ? {below}"
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (project_id, *params, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    async def list_project_targets(self) -> list[dict[str, Any]]:
        """Every project's target date (for the export)."""
        db = self._db
        fence, fence_params = fence_sql(self._fence, "project_id")
        where = f" WHERE {fence[0]}" if fence else ""
        async with db.query(
            f"SELECT project_id, target_at FROM project_targets{where} ORDER BY project_id",
            fence_params,
        ) as cur:
            return [dict(r) async for r in cur]
