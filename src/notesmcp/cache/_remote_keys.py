"""Stable provider keys for items whose ``external_id`` can change (``item_remote_keys``)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
    from notesmcp.storage.contract import Database
else:
    CacheHost = object

_BY_KEY = (
    "SELECT i.id, i.external_id FROM item_remote_keys k JOIN items i ON i.id = k.item_id "
    "WHERE k.source = ? AND k.remote_key = ?"
)
_BY_EXTERNAL = (
    "SELECT i.id, k.remote_key FROM items i LEFT JOIN item_remote_keys k ON k.item_id = i.id "
    "WHERE i.source = ? AND i.external_id = ?"
)


async def _park(db: Database, item_id: str, remote_key: str | None) -> None:
    """Move a row off an ``external_id`` another item now owns; its own sync files it again."""
    await db.execute(
        "UPDATE items SET external_id = external_id || '~' || ? WHERE id = ?",
        (remote_key or item_id, item_id),
    )


class RemoteKeysMixin(CacheHost):
    """Find a provider item by its stable key, refiling it when its ``external_id`` moved."""

    @writes
    async def resolve_remote_item(
        self, *, source: str, external_id: str, remote_key: str
    ) -> str | None:
        """The id of ``source``'s item keyed ``remote_key``, filed under ``external_id``.

        An item found by its key whose ``external_id`` changed is refiled under the new one; an
        item stored only under ``external_id`` with no key (from before keys) is the one meant.
        A row holding ``external_id`` with another key is moved aside first. None for an item
        new to the cache.
        """

        db = self._db
        keyed = await db.fetch_one(_BY_KEY, (source, remote_key))
        holder = await db.fetch_one(_BY_EXTERNAL, (source, external_id))
        if keyed is not None:
            item_id = str(keyed[0])
            if keyed[1] != external_id:
                if holder is not None:
                    await _park(db, str(holder[0]), holder[1])
                await db.execute(
                    "UPDATE items SET external_id = ? WHERE id = ?", (external_id, item_id)
                )
            return item_id
        if holder is None:
            return None
        if holder[1] is None:
            return str(holder[0])
        await _park(db, str(holder[0]), holder[1])
        return None

    @writes
    async def set_remote_key(self, *, source: str, item_id: str, remote_key: str) -> None:
        """Key ``item_id`` as ``remote_key``, replacing a key either of them had."""

        await self._db.execute(
            "DELETE FROM item_remote_keys WHERE (source = ? AND remote_key = ?) OR item_id = ?",
            (source, remote_key, item_id),
        )
        await self._db.execute(
            "INSERT INTO item_remote_keys (source, remote_key, item_id) VALUES (?, ?, ?)",
            (source, remote_key, item_id),
        )


__all__ = ["RemoteKeysMixin"]
