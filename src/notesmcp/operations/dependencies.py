"""Item dependency-edge operations."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import Body

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.core.services import ItemService
from notesmcp.registry import operation

WriteService = AggregatorService | ItemService


@operation(
    name="add_dependency",
    expose_as_mcp_tool=False,  # folded into manage_dependency; HTTP route retained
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
    await svc.add_dependency(as_item_id(blocker_id), as_item_id(blocked_id))
    return {"ok": True}


@operation(
    name="remove_dependency",
    expose_as_mcp_tool=False,  # folded into manage_dependency; HTTP route retained
    description="Remove a previously recorded blocker→blocked edge.",
)
async def remove_dependency(
    svc: WriteService,
    blocker_id: str,
    blocked_id: str,
) -> dict[str, Any]:
    """Remove a previously recorded blocker→blocked edge."""
    await svc.remove_dependency(as_item_id(blocker_id), as_item_id(blocked_id))
    return {"ok": True}


@operation(
    name="manage_dependency",
    description=(
        "Add or remove a blocker→blocked dependency edge.\n"
        "- action=add: record that blocker_id must be done before blocked_id "
        "(rejects cycles and self-dependencies)\n"
        "- action=remove: delete the edge\n"
        "Example: {action: 'add', blocker_id: 'A', blocked_id: 'B'}."
    ),
)
async def manage_dependency(
    svc: WriteService,
    action: str,
    blocker_id: Annotated[str, Body(embed=True)],
    blocked_id: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Consolidated dependency edge tool (add/remove_dependency stay HTTP-only)."""
    a, b = as_item_id(blocker_id), as_item_id(blocked_id)
    if action == "add":
        await svc.add_dependency(a, b)
    elif action == "remove":
        await svc.remove_dependency(a, b)
    else:
        raise ValidationError(field="action", reason="must be one of add|remove")
    return {"ok": True}
