"""Permanent removal of archived items and the rows and files that hang off them."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from notesmcp.cache._automation_agent_steps import forget_items
from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks, utc_iso

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_DEPENDENT_TABLES = (
    ("item_tags", "item_id"),
    # A run holds the rendered text of the item it was about: it goes with the item.
    ("automation_runs", "item_id"),
    ("dependencies", "blocker_id"),
    ("dependencies", "blocked_id"),
    ("item_links", "from_item_id"),
    ("item_links", "to_item_id"),
    ("item_wikilinks", "from_item_id"),
    ("item_title_aliases", "item_id"),
    ("attachments", "item_id"),
    ("pinned_items", "item_id"),
    ("item_priorities", "item_id"),
    ("item_assignees", "item_id"),
    ("item_mentions", "item_id"),
    ("item_plans", "item_id"),
    ("item_recurrence", "item_id"),
    ("item_recurrence_spawn", "item_id"),
    ("idempotency_keys", "target_id"),
    ("item_remote_keys", "item_id"),
)
# Ids per statement: well under every backend's bound-parameter limit.
_CHUNK = 500


# The day an item was archived, as an extra column of every item read.
ARCHIVED_AT = "(SELECT at FROM item_archived_at x WHERE x.item_id = items.id) AS archived_at"


async def mark_archiving(db: Any, item_id: str, archived: bool, at: str) -> None:
    """Keep the day an item was archived: set once, kept through edits, cleared on restore."""
    if archived:
        await db.execute(
            "INSERT INTO item_archived_at (item_id, at) VALUES (?, ?) "
            "ON CONFLICT (item_id) DO NOTHING",
            (item_id, at),
        )
    else:
        await db.execute("DELETE FROM item_archived_at WHERE item_id = ?", (item_id,))


class PurgeMixin(CacheHost):
    """Delete archived local items for good."""

    @writes
    async def delete_archived_items(
        self, item_ids: list[str]
    ) -> tuple[list[str], list[dict[str, str]], list[str]]:
        """Remove each archived local item; returns (deleted ids, skipped with reason, file names).

        An item that is not archived, not local, or unknown is skipped, never deleted: a synced
        item would come straight back on the next sync, so it has to be removed at the source.
        """
        db = self._db
        deleted: list[str] = []
        skipped: list[dict[str, str]] = []
        for item_id in dict.fromkeys(item_ids):
            async with db.query(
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
                deleted.append(item_id)
        return deleted, skipped, await self._remove_items(deleted)

    async def _remove_items(self, item_ids: list[str]) -> list[str]:
        """Delete items and their dependent rows, a chunk of ids per statement, all in one
        block; returns their attachments' file names."""
        files: list[str] = []
        async with self.transaction() as db:
            for start in range(0, len(item_ids), _CHUNK):
                chunk = item_ids[start : start + _CHUNK]
                marks = ", ".join("?" * len(chunk))
                async with db.query(
                    f"SELECT stored_name FROM attachments WHERE item_id IN ({marks}) "
                    "AND stored_name IS NOT NULL",
                    chunk,
                ) as cur:
                    files.extend([str(r["stored_name"]) async for r in cur])
                for table, column in _DEPENDENT_TABLES:
                    await db.execute(f"DELETE FROM {table} WHERE {column} IN ({marks})", chunk)
                await forget_items(db, chunk)
                await db.execute(
                    f"UPDATE items SET parent_item_id = NULL WHERE parent_item_id IN ({marks})",
                    chunk,
                )
                await db.execute(f"DELETE FROM items WHERE id IN ({marks})", chunk)
        return files

    async def list_archived_local_ids(
        self, *, archived_before: datetime | None = None
    ) -> list[str]:
        """Ids of archived local items, optionally only those last touched before a cutoff."""
        db = self._db
        sql = "SELECT id FROM items WHERE archived = 1 AND source = 'local'"
        params: list[Any] = []
        if archived_before is not None:
            # Counted from the archiving: an edit to an archived item must not restart it.
            sql += " AND id IN (SELECT item_id FROM item_archived_at WHERE at < ?)"
            params.append(utc_iso(archived_before))
        async with db.query(sql, params) as cur:
            return [str(r["id"]) async for r in cur]

    @writes
    async def remove_items_missing_upstream(
        self, *, source: str, present_external_ids: set[str]
    ) -> tuple[list[str], list[str]]:
        """Drop cached items of ``source`` whose upstream copy is gone; returns (ids, file names).

        Only for a sync that listed everything the source holds: an item with an external id that
        is not in ``present_external_ids`` was deleted upstream. Items never pushed (no external
        id) and the ``local`` source are never touched.
        """
        if source == "local":
            return [], []
        db = self._db
        async with db.query(
            "SELECT id, external_id FROM items "
            "WHERE source = ? AND external_id IS NOT NULL AND is_placeholder = 0",
            (source,),
        ) as cur:
            gone = [
                str(r["id"]) async for r in cur if str(r["external_id"]) not in present_external_ids
            ]
        return gone, await self._remove_items(gone)

    @writes
    async def remove_source_items(self, source: str) -> tuple[list[str], list[str]]:
        """Drop every cached item of a remote ``source``; returns (ids, file names)."""
        if source == "local":
            return [], []
        db = self._db
        async with db.query("SELECT id FROM items WHERE source = ?", (source,)) as cur:
            gone = [str(r["id"]) async for r in cur]
        return gone, await self._remove_items(gone)

    @writes
    async def remove_items_by_external_id(
        self, *, source: str, external_ids: set[str]
    ) -> tuple[list[str], list[str]]:
        """Drop cached items of ``source`` that the source reported deleted; (ids, file names)."""
        if source == "local" or not external_ids:
            return [], []
        gone: list[str] = []
        for part in chunks(sorted(external_ids)):
            async with self._db.query(
                "SELECT id FROM items WHERE source = ? AND external_id IN "
                f"({', '.join('?' for _ in part)})",
                (source, *part),
            ) as cur:
                gone.extend([str(row["id"]) async for row in cur])
        return gone, await self._remove_items(gone)

    @writes
    async def remove_orphan_placeholders(self, *, source: str) -> list[str]:
        """Drop ``source``'s placeholder rows that no item, edge, link or user data points at.

        A placeholder stands in for an upstream item named by a reference ("fixes #9") that has
        not synced; once nothing references it any more it is noise in the cache.
        """
        db = self._db
        async with db.query(
            "SELECT p.id FROM items p WHERE p.source = ? AND p.is_placeholder = 1"
            " AND NOT EXISTS (SELECT 1 FROM items c WHERE c.parent_item_id = p.id)"
            " AND NOT EXISTS (SELECT 1 FROM dependencies d"
            "   WHERE d.blocker_id = p.id OR d.blocked_id = p.id)"
            " AND NOT EXISTS (SELECT 1 FROM item_links l"
            "   WHERE l.from_item_id = p.id OR l.to_item_id = p.id)"
            " AND NOT EXISTS (SELECT 1 FROM record_item_links r WHERE r.item_id = p.id)"
            " AND NOT EXISTS (SELECT 1 FROM attachments a WHERE a.item_id = p.id)"
            " AND NOT EXISTS (SELECT 1 FROM pinned_items x WHERE x.item_id = p.id)"
            " AND NOT EXISTS (SELECT 1 FROM item_plans x WHERE x.item_id = p.id)",
            (source,),
        ) as cur:
            orphans = [str(r["id"]) for r in await cur.fetchall()]
        await self._remove_items(orphans)
        return orphans
