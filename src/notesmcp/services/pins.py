"""Pinned notes."""

from __future__ import annotations

from collections.abc import Iterable

from notesmcp.aggregator import AggregatorService
from notesmcp.services._shared import require_item
from notesmcp.services.types import WriteService


async def pinned_ids(agg: AggregatorService) -> list[str]:
    """Ids of pinned items, most recently pinned first."""
    return await agg.cache.list_pinned_ids()


async def pinned_among(svc: WriteService, ids: Iterable[str]) -> dict[str, str]:
    """Which of ``ids`` are pinned, and when, from one lookup (only the aggregator pins)."""
    if not isinstance(svc, AggregatorService):
        return {}
    wanted = set(ids)
    return {i: at for i, at in (await svc.cache.pinned_times()).items() if i in wanted}


async def pin(agg: AggregatorService, item_id: str) -> None:
    """Pin an item (a no-op when already pinned)."""
    await require_item(agg, item_id)
    await agg.cache.pin_item(item_id)


async def unpin(agg: AggregatorService, item_id: str) -> None:
    """Unpin an item (a no-op when not pinned)."""
    await agg.cache.unpin_item(item_id)
