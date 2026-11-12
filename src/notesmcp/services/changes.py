"""Who last changed an item."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.services.types import WriteService


async def latest_changes(svc: WriteService, item_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The newest logged change per item id; empty without the aggregator's change log."""
    if not isinstance(svc, AggregatorService) or not item_ids:
        return {}
    return await svc.cache.latest_changes(item_ids)
