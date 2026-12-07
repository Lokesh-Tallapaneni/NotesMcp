"""Assignees for local items: free text kept beside the item, and the owner's own name."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks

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
        conn = self._require_conn()
        if assignee is None:
            await conn.execute("DELETE FROM item_assignees WHERE item_id = ?", (item_id,))
            return
        await conn.execute(
            "INSERT INTO item_assignees (item_id, assignee, set_at) VALUES (?, ?, ?) "
            "ON CONFLICT(item_id) DO UPDATE SET assignee = excluded.assignee, "
            "set_at = excluded.set_at",
            (item_id, assignee, datetime.now(UTC).isoformat()),
        )

    async def get_assignees(self, item_ids: list[str]) -> dict[str, str]:
        """Assignee per item id; items without one are absent."""
        if not item_ids:
            return {}
        conn = self._require_conn()
        found: dict[str, str] = {}
        for chunk in chunks(item_ids):
            async with conn.execute(
                "SELECT item_id, assignee FROM item_assignees "
                f"WHERE item_id IN ({','.join('?' * len(chunk))})",
                chunk,
            ) as cur:
                found.update({str(r["item_id"]): str(r["assignee"]) async for r in cur})
        return found

    async def list_assignees(self) -> list[tuple[str, str]]:
        """Every (item id, assignee) pair, for the export."""
        conn = self._require_conn()
        async with conn.execute("SELECT item_id, assignee FROM item_assignees") as cur:
            return [(str(r["item_id"]), str(r["assignee"])) async for r in cur]

    async def list_recent_assignees(self, *, limit: int = 20) -> list[str]:
        """Distinct assignees, most recently set first (case-insensitive distinct)."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT assignee, MAX(set_at) AS last FROM item_assignees "
            "GROUP BY assignee COLLATE NOCASE ORDER BY last DESC LIMIT ?",
            (limit,),
        ) as cur:
            return [str(r["assignee"]) async for r in cur]

    async def get_my_name(self) -> str:
        """The owner's name for "assigned to me" on local items ("" when not set)."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT value FROM app_settings WHERE key = ?", (_MY_NAME_KEY,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["value"]) if row and row["value"] else ""

    @writes
    async def set_my_name(self, name: str) -> None:
        """Store the owner's name; ``""`` clears it."""
        conn = self._require_conn()
        if not name:
            await conn.execute("DELETE FROM app_settings WHERE key = ?", (_MY_NAME_KEY,))
            return
        await conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (_MY_NAME_KEY, name, datetime.now(UTC).isoformat()),
        )
