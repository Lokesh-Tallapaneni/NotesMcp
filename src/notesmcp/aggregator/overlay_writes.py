"""Pin, priority and plan: settings kept beside an item on this server, written through the gate."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from notesmcp.aggregator.write_gate import WriteGate
from notesmcp.cache._priorities import PRIORITY_LEVELS
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId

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


__all__ = ["OverlayWrites"]
