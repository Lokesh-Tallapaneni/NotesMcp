"""Pin, priority, plan and repeat: settings kept beside an item, written through the gate."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator.write_gate import WriteGate
from notesmcp.cache._priorities import PRIORITY_LEVELS
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.core.models import is_local
from notesmcp.core.recurrence import parse_rule

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache


class OverlayWrites(WriteGate):
    """Mixed into ``WritesCollaborator``; each method is one logged, revertable op.

    A change here moves a local item's ``updated_at`` like an edit of its row, so ``If-Match``
    and ``expected_updated_at`` catch a client that writes from an older read; setting what is
    already set keeps it. A synced item's ``updated_at`` is its source's, so it stays.
    """

    _cache: UnifiedCache
    _clock: Callable[[], datetime]

    async def _overlay(
        self,
        item_id: str,
        op: str,
        read: Callable[[], Awaitable[object]],
        write: Callable[[dict[str, Any]], Awaitable[None]],
        *,
        local_only: bool = True,
    ) -> None:
        """Run ``write`` through the gate, then move the version when ``read`` sees a change."""

        async def apply(row: dict[str, Any]) -> None:
            before = await read()
            await write(row)
            if is_local(str(row["source"])) and await read() != before:
                await self._cache.stamp_item_updated(item_id, self._clock())

        await self._gated(item_id, op, apply, local_only=local_only)

    def _pinned(self, item_id: str) -> Callable[[], Awaitable[object]]:
        return lambda: self._cache.get_pinned_times_by_ids([item_id])

    async def pin_item(self, item_id: ItemId | str) -> None:
        """Pin an item (a no-op when it is already pinned)."""
        key = str(item_id)

        async def write(_row: dict[str, Any]) -> None:
            await self._cache.pin_item(key)

        await self._overlay(key, "pin_item", self._pinned(key), write)

    async def unpin_item(self, item_id: ItemId | str) -> None:
        """Unpin an item (a no-op when it is not pinned)."""
        key = str(item_id)

        async def write(_row: dict[str, Any]) -> None:
            await self._cache.unpin_item(key)

        await self._overlay(key, "unpin_item", self._pinned(key), write)

    async def set_priority(self, item_id: ItemId | str, level: str | None) -> None:
        """Set the item's priority level; ``None`` clears it."""
        if level is not None and level not in PRIORITY_LEVELS:
            raise ValidationError(
                field="priority", reason=f"must be one of {', '.join(PRIORITY_LEVELS)}"
            )
        key = str(item_id)

        async def write(_row: dict[str, Any]) -> None:
            await self._cache.set_priority(key, level)

        await self._overlay(key, "set_priority", lambda: self._cache.get_priorities([key]), write)

    async def set_plan(
        self, item_id: ItemId | str, day: str | None, *, evening: bool = False
    ) -> None:
        """Plan the item for ``day`` (``YYYY-MM-DD``, already checked); ``None`` clears it."""
        key = str(item_id)

        async def write(_row: dict[str, Any]) -> None:
            await self._cache.set_plan(key, day, evening=evening)

        await self._overlay(key, "set_plan", lambda: self._cache.get_plans([key]), write)

    async def set_repeat(self, item_id: ItemId | str, rule: str | None) -> None:
        """Make a local task repeat by ``rule`` (a phrase or stored key); ``None`` stops it.

        Not local-only: the synced-item rule is decided by the item's source. A Todoist task keeps
        its repeat at Todoist and goes through ``set_remote_repeat`` instead.
        """
        stored = parse_rule(rule).key() if rule is not None else None
        key = str(item_id)

        async def write(row: dict[str, Any]) -> None:
            if not is_local(str(row["source"])):
                raise ValidationError(
                    field="repeat",
                    reason=f"this task lives in {row['source']}; its repeat is kept there",
                )
            await self._cache.set_recurrence(key, stored)

        await self._overlay(
            key, "set_repeat", lambda: self._cache.get_recurrences([key]), write, local_only=False
        )


__all__ = ["OverlayWrites"]
