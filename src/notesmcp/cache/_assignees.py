"""Assignees for local items: free text kept beside the item, and the owner's own name."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks, fenced_items_sql

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_MY_NAME_KEY = "my_name"


class AssigneesMixin(CacheHost):
    """Set, clear and read local assignees, and the name that "assigned to me" matches."""

    @writes
    async def set_assignee(self, item_id: str, assignee: str | None) -> None:
        """Set an item's assignee; ``None`` clears it."""
        db = self._db
        if assignee is None:
            await db.execute("DELETE FROM item_assignees WHERE item_id = ?", (item_id,))
            return
        await db.execute(
            "INSERT INTO item_assignees (item_id, assignee, set_at) VALUES (?, ?, ?) "
            "ON CONFLICT(item_id) DO UPDATE SET assignee = excluded.assignee, "
            "set_at = excluded.set_at",
            (item_id, assignee, datetime.now(UTC).isoformat()),
        )

    @writes
    async def set_payload_assignee(
        self, item_id: str, display_name: str | None, unique_name: str | None
    ) -> None:
        """Show a synced item's new assignee now; its next sync rewrites the payload anyway."""
        db = self._db
        row = await db.fetch_one("SELECT raw_payload FROM items WHERE id = ?", (item_id,))
        if row is None:
            return
        try:
            payload = json.loads(row["raw_payload"] or "")
        except ValueError:
            payload = None
        clearing = display_name is None and unique_name is None
        if not isinstance(payload, dict):
            if clearing:
                return
            payload = {}
        if clearing:
            payload.pop("assignee", None)
        else:
            payload["assignee"] = {"displayName": display_name, "uniqueName": unique_name}
        await db.execute(
            "UPDATE items SET raw_payload = ? WHERE id = ?",
            (json.dumps(payload, separators=(",", ":")), item_id),
        )

    async def get_assignees(self, item_ids: list[str]) -> dict[str, str]:
        """Assignee per item id; items without one are absent."""
        if not item_ids:
            return {}
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        found: dict[str, str] = {}
        for chunk in chunks(item_ids):
            async with db.query(
                "SELECT item_id, assignee FROM item_assignees "
                f"WHERE item_id IN ({','.join('?' * len(chunk))}){fence}",
                [*chunk, *fence_params],
            ) as cur:
                found.update({str(r["item_id"]): str(r["assignee"]) async for r in cur})
        return found

    async def list_assignees(self) -> list[tuple[str, str]]:
        """Every (item id, assignee) pair, for the export."""
        db = self._db
        async with db.query("SELECT item_id, assignee FROM item_assignees") as cur:
            return [(str(r["item_id"]), str(r["assignee"])) async for r in cur]

    async def get_my_name(self) -> str:
        """The owner's name for "assigned to me" on local items ("" when not set)."""
        db = self._db
        async with db.query("SELECT value FROM app_settings WHERE key = ?", (_MY_NAME_KEY,)) as cur:
            row = await cur.fetchone()
        return str(row["value"]) if row and row["value"] else ""

    @writes
    async def set_my_name(self, name: str) -> None:
        """Store the owner's name; ``""`` clears it."""
        db = self._db
        if not name:
            await db.execute("DELETE FROM app_settings WHERE key = ?", (_MY_NAME_KEY,))
            return
        await db.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (_MY_NAME_KEY, name, datetime.now(UTC).isoformat()),
        )
