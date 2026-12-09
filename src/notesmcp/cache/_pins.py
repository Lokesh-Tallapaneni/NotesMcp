"""Pinned items: which notes sit in the Pinned group at the top of the Notes list."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import fenced_items_sql

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


class PinsMixin(CacheHost):
    """Pin, unpin and list pinned item ids."""

    @writes
    async def pin_item(self, item_id: str) -> None:
        """Pin an item (a no-op when it is already pinned)."""
        conn = self._require_conn()
        await conn.execute(
            "INSERT OR IGNORE INTO pinned_items (item_id, pinned_at) VALUES (?, ?)",
            (item_id, datetime.now(UTC).isoformat()),
        )

    @writes
    async def unpin_item(self, item_id: str) -> None:
        """Unpin an item (a no-op when it is not pinned)."""
        conn = self._require_conn()
        await conn.execute("DELETE FROM pinned_items WHERE item_id = ?", (item_id,))

    async def get_pinned_times(self) -> dict[str, str]:
        """Item id to the time it was pinned, most recently pinned first."""
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with conn.execute(
            f"SELECT item_id, pinned_at FROM pinned_items WHERE 1{fence} "
            "ORDER BY pinned_at DESC, item_id",
            fence_params,
        ) as cur:
            return {str(r["item_id"]): str(r["pinned_at"]) async for r in cur}

    async def get_pinned_times_by_ids(self, item_ids: list[str]) -> dict[str, str]:
        """Pin time of each of ``item_ids`` that is pinned; the others are left out."""
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        found: dict[str, str] = {}
        for start in range(0, len(item_ids), 500):
            chunk = item_ids[start : start + 500]
            async with conn.execute(
                "SELECT item_id, pinned_at FROM pinned_items "
                f"WHERE item_id IN ({','.join('?' * len(chunk))}){fence}",
                (*chunk, *fence_params),
            ) as cur:
                found.update({str(r["item_id"]): str(r["pinned_at"]) async for r in cur})
        return found

    async def list_pinned_ids(self) -> list[str]:
        """Pinned item ids, most recently pinned first."""
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with conn.execute(
            f"SELECT item_id FROM pinned_items WHERE 1{fence} ORDER BY pinned_at DESC, item_id",
            fence_params,
        ) as cur:
            return [str(r["item_id"]) async for r in cur]
