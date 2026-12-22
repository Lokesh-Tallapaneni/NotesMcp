"""Uninstalling the desktop app from Settings: what would be lost, and the typed-count check."""

from __future__ import annotations

from collections.abc import Sequence

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ConfirmRequiredError
from notesmcp.core.models import LOCAL_SOURCE


async def local_item_count(agg: AggregatorService) -> int:
    """Items that live only here (archived ones too); synced items stay in their services."""
    return await agg.cache.count_items(source=LOCAL_SOURCE)


async def check_uninstall(
    agg: AggregatorService, *, delete_data: bool, confirm: int | None, folders: Sequence[str]
) -> None:
    """Deleting the data needs ``confirm`` equal to the count of local items, typed by a person.

    ``folders`` are where NotesMCP's files are deleted from, named in the answer so the person
    sees them before agreeing.
    """
    if not delete_data:
        return
    count = await local_item_count(agg)
    if confirm != count:
        raise ConfirmRequiredError(
            f"this deletes NotesMCP's data with {count} local item(s) for good; "
            "type the count to confirm",
            details={"items": count, "folders": list(folders)},
        )


__all__ = ["check_uninstall", "local_item_count"]
