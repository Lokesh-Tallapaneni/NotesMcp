"""Repeat rules kept beside the item, and the follow-up task each completion created."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks, fenced_items_sql

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


class RecurrenceMixin(CacheHost):
    """Set, clear and read repeat rules and the spawned follow-ups."""

    @writes
    async def set_recurrence(self, item_id: str, rule: str | None) -> None:
        """Store the rule key (``weeks:2``); ``None`` clears it."""
        db = self._db
        if rule is None:
            await db.execute("DELETE FROM item_recurrence WHERE item_id = ?", (item_id,))
            return
        await db.execute(
            "INSERT INTO item_recurrence (item_id, rule, set_at) VALUES (?, ?, ?) "
            "ON CONFLICT(item_id) DO UPDATE SET rule = excluded.rule, set_at = excluded.set_at",
            (item_id, rule, datetime.now(UTC).isoformat()),
        )

    async def get_recurrences(self, item_ids: list[str] | None = None) -> dict[str, str]:
        """Rule key per item id; items that do not repeat are absent."""
        db = self._db
        if item_ids is not None and not item_ids:
            return {}
        sql = "SELECT item_id, rule FROM item_recurrence"
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        if item_ids is None:
            async with db.query(f"{sql} WHERE TRUE{fence}", fence_params) as cur:
                return {str(r["item_id"]): str(r["rule"]) async for r in cur}
        found: dict[str, str] = {}
        for chunk in chunks(item_ids):
            where = f" WHERE item_id IN ({','.join('?' * len(chunk))}){fence}"
            async with db.query(sql + where, [*chunk, *fence_params]) as cur:
                found.update({str(r["item_id"]): str(r["rule"]) async for r in cur})
        return found

    @writes
    async def record_spawn(self, item_id: str, next_id: str) -> None:
        """Remember the follow-up created when ``item_id`` was completed."""
        db = self._db
        await db.execute(
            "INSERT INTO item_recurrence_spawn (item_id, next_id, at) VALUES (?, ?, ?) "
            "ON CONFLICT(item_id) DO UPDATE SET next_id = excluded.next_id, at = excluded.at",
            (item_id, next_id, datetime.now(UTC).isoformat()),
        )

    async def get_spawn(self, item_id: str) -> str | None:
        """The follow-up created when ``item_id`` was completed, if any."""
        db = self._db
        async with db.query(
            "SELECT next_id FROM item_recurrence_spawn WHERE item_id = ?", (item_id,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["next_id"]) if row else None

    @writes
    async def clear_spawn(self, item_id: str) -> None:
        db = self._db
        await db.execute("DELETE FROM item_recurrence_spawn WHERE item_id = ?", (item_id,))
