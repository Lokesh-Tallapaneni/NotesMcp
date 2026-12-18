"""Plans: the day (and part of the day) a person means to do a task, apart from its deadline."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks, fenced_items_sql

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


class PlansMixin(CacheHost):
    """Set, clear and read the plan for an item."""

    @writes
    async def set_plan(self, item_id: str, plan_date: str | None, *, evening: bool = False) -> None:
        """Plan an item for a local day (``YYYY-MM-DD``); ``None`` clears the plan."""
        db = self._db
        if plan_date is None:
            await db.execute("DELETE FROM item_plans WHERE item_id = ?", (item_id,))
            return
        await db.execute(
            "INSERT INTO item_plans (item_id, plan_date, evening, set_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(item_id) DO UPDATE SET plan_date = excluded.plan_date, "
            "evening = excluded.evening, set_at = excluded.set_at",
            (item_id, plan_date, int(evening), datetime.now(UTC).isoformat()),
        )

    async def get_plans(
        self, item_ids: list[str] | None = None, *, up_to: str | None = None
    ) -> dict[str, dict[str, object]]:
        """Plan per item id; ``up_to`` keeps plans for that day or earlier (they roll over)."""
        db = self._db
        if item_ids is not None and not item_ids:
            return {}
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        found: dict[str, dict[str, object]] = {}
        groups: list[list[str] | None] = [None] if item_ids is None else list(chunks(item_ids))
        for chunk in groups:
            wheres: list[str] = []
            params: list[str] = []
            if chunk is not None:
                wheres.append(f"item_id IN ({','.join('?' * len(chunk))})")
                params += chunk
            if up_to is not None:
                wheres.append("plan_date <= ?")
                params.append(up_to)
            sql = "SELECT item_id, plan_date, evening FROM item_plans WHERE TRUE"
            sql += "".join(f" AND {w}" for w in wheres) + fence
            async with db.query(sql, [*params, *fence_params]) as cur:
                async for r in cur:
                    found[str(r["item_id"])] = {
                        "day": str(r["plan_date"]),
                        "evening": bool(r["evening"]),
                    }
        return found
