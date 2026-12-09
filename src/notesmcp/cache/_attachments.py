"""Attachment metadata: which files belong to which item."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import fenced_items_sql

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_COLUMNS = (
    "id, item_id, source, external_id, file_name, mime_type, size_bytes, upstream_url, "
    "stored_name, added_by, created_at"
)


class AttachmentsMixin(CacheHost):
    """Create, list, read and delete attachment rows."""

    @writes
    async def add_attachment(
        self,
        *,
        id: str,
        item_id: str,
        file_name: str,
        mime_type: str,
        size_bytes: int,
        stored_name: str | None,
        added_by: str,
        created_at: str,
        source: str = "local",
        external_id: str | None = None,
        upstream_url: str | None = None,
    ) -> None:
        """Record one attachment."""
        conn = self._require_conn()
        await conn.execute(
            f"INSERT INTO attachments ({_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                id,
                item_id,
                source,
                external_id,
                file_name,
                mime_type,
                size_bytes,
                upstream_url,
                stored_name,
                added_by,
                created_at,
            ),
        )

    async def list_attachments(self, item_id: str) -> list[dict[str, Any]]:
        """An item's attachments, oldest first."""
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with conn.execute(
            f"SELECT {_COLUMNS} FROM attachments WHERE item_id = ?{fence} ORDER BY created_at, id",
            (item_id, *fence_params),
        ) as cur:
            return [dict(r) async for r in cur]

    async def get_attachment(self, attachment_id: str) -> dict[str, Any] | None:
        """One attachment row, or None."""
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with conn.execute(
            f"SELECT {_COLUMNS} FROM attachments WHERE id = ?{fence}",
            (attachment_id, *fence_params),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    @writes
    async def delete_attachment(self, attachment_id: str) -> bool:
        """Remove one attachment row. True when a row was deleted."""
        conn = self._require_conn()
        cur = await conn.execute("DELETE FROM attachments WHERE id = ?", (attachment_id,))
        return cur.rowcount > 0

    async def list_all_attachments(self) -> list[dict[str, Any]]:
        """Every attachment row of every item, oldest first (for the export)."""
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with conn.execute(
            f"SELECT {_COLUMNS} FROM attachments WHERE 1{fence} ORDER BY created_at, id",
            fence_params,
        ) as cur:
            return [dict(r) async for r in cur]
