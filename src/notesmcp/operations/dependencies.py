"""Item dependency-edge operations."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.services import ItemService
from notesmcp.registry import operation

WriteService = AggregatorService | ItemService


@operation(
    name="add_dependency",
    description=(
        "Record that 'blocker_id' must be done before 'blocked_id'. Rejects "
        "cycles and self-dependencies."
    ),
)
async def add_dependency(
    svc: WriteService,
    blocker_id: str,
    blocked_id: str,
) -> dict[str, Any]:
    """Record that ``blocker_id`` blocks ``blocked_id``."""
    await svc.add_dependency(blocker_id, blocked_id)  # type: ignore[arg-type]
    return {"ok": True}


@operation(
    name="remove_dependency",
    description="Remove a previously recorded blocker→blocked edge.",
)
async def remove_dependency(
    svc: WriteService,
    blocker_id: str,
    blocked_id: str,
) -> dict[str, Any]:
    """Remove a previously recorded blocker→blocked edge."""
    await svc.remove_dependency(blocker_id, blocked_id)  # type: ignore[arg-type]
    return {"ok": True}
