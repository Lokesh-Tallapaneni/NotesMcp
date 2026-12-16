"""Saved views: a name plus the choices made on one page (its scope)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.core.ulid import new_ulid

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


class SavedViewsMixin(CacheHost):
    """Create, list and delete saved views."""

    @writes
    async def save_view(
        self, scope: str, name: str, state: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Store a view; ``None`` when the page already has a view with that name (any case)."""
        db = self._db
        view_id = new_ulid()
        changed = await db.execute(
            "INSERT INTO saved_views (id, scope, name, state, created_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (view_id, scope, name, json.dumps(state), datetime.now(UTC).isoformat()),
        )
        if changed == 0:
            return None
        return {"id": view_id, "scope": scope, "name": name, "state": state}

    async def list_saved_views(self, scope: str | None = None) -> list[dict[str, Any]]:
        """One page's views oldest first, or every page's (the export) when ``scope`` is None."""
        if self._fence is not None:
            return []  # saved views are the owner's; a fenced key sees none
        db = self._db
        sql = "SELECT id, scope, name, state FROM saved_views"
        params: tuple[str, ...] = ()
        if scope is not None:
            sql += " WHERE scope = ?"
            params = (scope,)
        async with db.query(sql + " ORDER BY created_at", params) as cur:
            return [
                {
                    "id": str(r["id"]),
                    "scope": str(r["scope"]),
                    "name": str(r["name"]),
                    "state": json.loads(str(r["state"])),
                }
                async for r in cur
            ]

    @writes
    async def rename_saved_view(self, view_id: str, name: str) -> dict[str, Any] | None:
        """Rename a view; ``None`` when another view on its page has that name (any case).

        Raises nothing for an unknown id: the caller checks ``get_saved_view`` first.
        """
        db = self._db
        changed = await db.execute(
            "UPDATE saved_views SET name = ? WHERE id = ? AND NOT EXISTS ("
            "SELECT 1 FROM saved_views other WHERE other.scope = saved_views.scope "
            "AND lower(other.name) = lower(?) AND other.id <> ?)",
            (name, view_id, name, view_id),
        )
        if changed == 0:
            return None
        return await self.get_saved_view(view_id)

    async def get_saved_view(self, view_id: str) -> dict[str, Any] | None:
        """One view by id, or ``None``; a fenced key sees none, as with the list."""
        if self._fence is not None:
            return None
        async with self._db.query(
            "SELECT id, scope, name, state FROM saved_views WHERE id = ?", (view_id,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        return {
            "id": str(row["id"]),
            "scope": str(row["scope"]),
            "name": str(row["name"]),
            "state": json.loads(str(row["state"])),
        }

    @writes
    async def delete_saved_view(self, view_id: str) -> bool:
        db = self._db
        changed = await db.execute("DELETE FROM saved_views WHERE id = ?", (view_id,))
        return changed > 0
