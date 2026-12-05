"""Pin, priority, plan and repeat: settings kept beside an item, written through the gate."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from notesmcp.aggregator.provider import is_local
from notesmcp.aggregator.write_gate import WriteGate
from notesmcp.cache._priorities import PRIORITY_LEVELS
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.core.recurrence import parse_rule

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache


class OverlayWrites(WriteGate):
    """Mixed into ``WritesCollaborator``; each method is one logged, revertable op."""

    _cache: UnifiedCache

    async def pin_item(self, item_id: ItemId | str) -> None:
        """Pin an item (a no-op when it is already pinned)."""

        async def apply(_row: dict[str, Any]) -> None:
            await self._cache.pin_item(str(item_id))

        await self._gated(str(item_id), "pin_item", apply, local_only=True)

    async def unpin_item(self, item_id: ItemId | str) -> None:
        """Unpin an item (a no-op when it is not pinned)."""

        async def apply(_row: dict[str, Any]) -> None:
            await self._cache.unpin_item(str(item_id))

        await self._gated(str(item_id), "unpin_item", apply, local_only=True)

    async def set_priority(self, item_id: ItemId | str, level: str | None) -> None:
        """Set the item's priority level; ``None`` clears it."""
        if level is not None and level not in PRIORITY_LEVELS:
            raise ValidationError(
                field="priority", reason=f"must be one of {', '.join(PRIORITY_LEVELS)}"
            )

        async def apply(_row: dict[str, Any]) -> None:
            await self._cache.set_priority(str(item_id), level)

        await self._gated(str(item_id), "set_priority", apply, local_only=True)

    async def set_plan(
        self, item_id: ItemId | str, day: str | None, *, evening: bool = False
    ) -> None:
        """Plan the item for ``day`` (``YYYY-MM-DD``, already checked); ``None`` clears it."""

        async def apply(_row: dict[str, Any]) -> None:
            await self._cache.set_plan(str(item_id), day, evening=evening)

        await self._gated(str(item_id), "set_plan", apply, local_only=True)

    async def set_repeat(self, item_id: ItemId | str, rule: str | None) -> None:
        """Make a local task repeat by ``rule`` (a phrase or stored key); ``None`` stops it.

        Not local-only: the synced-item rule is decided by the item's source. A Todoist task keeps
        its repeat at Todoist and goes through ``set_remote_repeat`` instead.
        """
        stored = parse_rule(rule).key() if rule is not None else None

        async def apply(row: dict[str, Any]) -> None:
            if not is_local(str(row["source"])):
                raise ValidationError(
                    field="repeat",
                    reason=f"this task lives in {row['source']}; its repeat is kept there",
                )
            await self._cache.set_recurrence(str(item_id), stored)

        await self._gated(str(item_id), "set_repeat", apply, local_only=False)


__all__ = ["OverlayWrites"]
