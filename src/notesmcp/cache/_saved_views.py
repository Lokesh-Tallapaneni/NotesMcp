"""Saved Tasks views: a name plus the filters and grouping chosen on the page."""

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
    async def save_view(self, name: str, state: dict[str, Any]) -> dict[str, Any] | None:
        """Store a view; ``None`` when a view with that name (any case) already exists."""
        conn = self._require_conn()
        view_id = new_ulid()
        cur = await conn.execute(
            "INSERT OR IGNORE INTO saved_views (id, name, state, created_at) VALUES (?, ?, ?, ?)",
            (view_id, name, json.dumps(state), datetime.now(UTC).isoformat()),
        )
        if cur.rowcount == 0:
            return None
        return {"id": view_id, "name": name, "state": state}

    async def list_saved_views(self) -> list[dict[str, Any]]:
        if self._fence is not None:
            return []  # saved views are the owner's; a fenced key sees none
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id, name, state FROM saved_views ORDER BY created_at"
        ) as cur:
            return [
                {"id": str(r["id"]), "name": str(r["name"]), "state": json.loads(str(r["state"]))}
                async for r in cur
            ]

    @writes
    async def delete_saved_view(self, view_id: str) -> bool:
        conn = self._require_conn()
        cur = await conn.execute("DELETE FROM saved_views WHERE id = ?", (view_id,))
        return cur.rowcount > 0
