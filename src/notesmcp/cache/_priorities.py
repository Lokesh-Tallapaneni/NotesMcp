"""Item priorities: a local-only level kept beside the item, whatever its source."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks, fenced_items_sql
from notesmcp.core.models import PRIORITY_LEVELS

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

__all__ = ["PRIORITY_LEVELS", "PrioritiesMixin"]


class PrioritiesMixin(CacheHost):
    """Set, clear and read item priorities."""

    @writes
    async def set_priority(self, item_id: str, level: str | None) -> None:
        """Set an item's priority; ``None`` clears it."""
        db = self._db
        if level is None:
            await db.execute("DELETE FROM item_priorities WHERE item_id = ?", (item_id,))
            return
        await db.execute(
            "INSERT INTO item_priorities (item_id, level, set_at) VALUES (?, ?, ?) "
            "ON CONFLICT(item_id) DO UPDATE SET level = excluded.level, set_at = excluded.set_at",
            (item_id, level, datetime.now(UTC).isoformat()),
        )

    async def get_priorities(self, item_ids: list[str] | None = None) -> dict[str, str]:
        """Priority per item id; items without one are absent. ``None`` reads every row."""
        db = self._db
        if item_ids is not None and not item_ids:
            return {}
        sql = "SELECT item_id, level FROM item_priorities"
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        if item_ids is None:
            async with db.query(f"{sql} WHERE TRUE{fence}", fence_params) as cur:
                return {str(r["item_id"]): str(r["level"]) async for r in cur}
        found: dict[str, str] = {}
        for chunk in chunks(item_ids):
            where = f" WHERE item_id IN ({','.join('?' * len(chunk))}){fence}"
            async with db.query(sql + where, [*chunk, *fence_params]) as cur:
                found.update({str(r["item_id"]): str(r["level"]) async for r in cur})
        return found
