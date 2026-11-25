"""Repeat rules kept beside the item, and the follow-up task each completion created."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import aiosqlite


class RecurrenceMixin:
    """Set, clear and read repeat rules and the spawned follow-ups."""

    if TYPE_CHECKING:

        def _require_conn(self) -> aiosqlite.Connection: ...

    async def set_recurrence(self, item_id: str, rule: str | None) -> None:
        """Store the rule key (``weeks:2``); ``None`` clears it."""
        conn = self._require_conn()
        if rule is None:
            await conn.execute("DELETE FROM item_recurrence WHERE item_id = ?", (item_id,))
            return
        await conn.execute(
            "INSERT INTO item_recurrence (item_id, rule, set_at) VALUES (?, ?, ?) "
            "ON CONFLICT(item_id) DO UPDATE SET rule = excluded.rule, set_at = excluded.set_at",
            (item_id, rule, datetime.now(UTC).isoformat()),
        )

    async def get_recurrences(self, item_ids: list[str] | None = None) -> dict[str, str]:
        """Rule key per item id; items that do not repeat are absent."""
        conn = self._require_conn()
        if item_ids is not None and not item_ids:
            return {}
        sql = "SELECT item_id, rule FROM item_recurrence"
        params: list[str] = []
        if item_ids is not None:
            sql += f" WHERE item_id IN ({','.join('?' * len(item_ids))})"
            params = list(item_ids)
        async with conn.execute(sql, params) as cur:
            return {str(r["item_id"]): str(r["rule"]) async for r in cur}

    async def record_spawn(self, item_id: str, next_id: str) -> None:
        """Remember the follow-up created when ``item_id`` was completed."""
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO item_recurrence_spawn (item_id, next_id, at) VALUES (?, ?, ?) "
            "ON CONFLICT(item_id) DO UPDATE SET next_id = excluded.next_id, at = excluded.at",
            (item_id, next_id, datetime.now(UTC).isoformat()),
        )

    async def get_spawn(self, item_id: str) -> str | None:
        """The follow-up created when ``item_id`` was completed, if any."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT next_id FROM item_recurrence_spawn WHERE item_id = ?", (item_id,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["next_id"]) if row else None

    async def clear_spawn(self, item_id: str) -> None:
        conn = self._require_conn()
        await conn.execute("DELETE FROM item_recurrence_spawn WHERE item_id = ?", (item_id,))
