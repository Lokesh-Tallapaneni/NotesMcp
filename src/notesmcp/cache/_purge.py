"""Permanent removal of archived items and the rows and files that hang off them."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

import aiosqlite

_DEPENDENT_TABLES = (
    ("item_tags", "item_id"),
    ("dependencies", "blocker_id"),
    ("dependencies", "blocked_id"),
    ("item_links", "from_item_id"),
    ("item_links", "to_item_id"),
    ("attachments", "item_id"),
    ("pinned_items", "item_id"),
    ("item_priorities", "item_id"),
    ("idempotency_keys", "target_id"),
)


class PurgeMixin:
    """Delete archived local items for good."""

    if TYPE_CHECKING:

        def _require_conn(self) -> aiosqlite.Connection: ...

    async def delete_archived_items(
        self, item_ids: list[str]
    ) -> tuple[list[str], list[dict[str, str]], list[str]]:
        """Remove each archived local item; returns (deleted ids, skipped with reason, file names).

        An item that is not archived, not local, or unknown is skipped, never deleted: a synced
        item would come straight back on the next sync, so it has to be removed at the source.
        """
        conn = self._require_conn()
        deleted: list[str] = []
        skipped: list[dict[str, str]] = []
        files: list[str] = []
        for item_id in dict.fromkeys(item_ids):
            async with conn.execute(
                "SELECT source, archived FROM items WHERE id = ?", (item_id,)
            ) as cur:
                row = await cur.fetchone()
            if row is None:
                skipped.append({"id": item_id, "reason": "not found"})
            elif not row["archived"]:
                skipped.append({"id": item_id, "reason": "not archived"})
            elif row["source"] != "local":
                skipped.append({"id": item_id, "reason": "synced item: delete it at the source"})
            else:
                files.extend(await self._remove_item(item_id))
                deleted.append(item_id)
        return deleted, skipped, files

    async def _remove_item(self, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT stored_name FROM attachments WHERE item_id = ? AND stored_name IS NOT NULL",
            (item_id,),
        ) as cur:
            files = [str(r["stored_name"]) async for r in cur]
        for table, column in _DEPENDENT_TABLES:
            await conn.execute(f"DELETE FROM {table} WHERE {column} = ?", (item_id,))
        await conn.execute(
            "UPDATE items SET parent_item_id = NULL WHERE parent_item_id = ?", (item_id,)
        )
        await conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        return files

    async def list_archived_local_ids(
        self, *, archived_before: datetime | None = None
    ) -> list[str]:
        """Ids of archived local items, optionally only those last touched before a cutoff."""
        conn = self._require_conn()
        sql = "SELECT id FROM items WHERE archived = 1 AND source = 'local'"
        params: list[Any] = []
        if archived_before is not None:
            sql += " AND updated_at < ?"
            params.append(archived_before.isoformat())
        async with conn.execute(sql, params) as cur:
            return [str(r["id"]) async for r in cur]
