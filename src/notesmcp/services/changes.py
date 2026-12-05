"""Who last changed an item."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import Actor
from notesmcp.services.types import WriteService


async def latest_changes(svc: WriteService, item_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The newest logged change per item id; empty without the aggregator's change log."""
    if not isinstance(svc, AggregatorService) or not item_ids:
        return {}
    return await svc.cache.latest_changes(item_ids)


async def record_refused_write(
    agg: AggregatorService,
    *,
    item_id: str,
    op: str,
    needed: str,
    actor: Actor,
    request_id: str | None,
) -> None:
    """Log that a key was refused a write to an item; an id that does not exist is not logged."""
    await agg.cache.record_refusal(
        item_id=item_id, op=op, needed=needed, actor=actor, request_id=request_id
    )
