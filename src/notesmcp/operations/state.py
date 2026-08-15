"""State mutator operations."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.dates import parse_when
from notesmcp.core.ids import as_item_id, as_project_id
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_item
from notesmcp.registry import operation

WriteService = AggregatorService | ItemService


@operation(
    name="set_due",
    expose_as_mcp_tool=False,  # folded into update_item; HTTP route retained
    description=(
        "Set or clear a due date. Pass due=null to clear. Accepts ISO 8601 or natural language."
    ),
)
async def set_due(
    svc: WriteService,
    item_id: str,
    due: str | None = None,
) -> dict[str, Any]:
    """Set or clear an item's due date."""
    # parse_when(None) → None is the documented clear-due semantics
    return serialize_item(await svc.set_due(as_item_id(item_id), parse_when(due)))


@operation(
    name="set_project",
    expose_as_mcp_tool=False,  # folded into update_item; HTTP route retained
    description=(
        "Assign an item to a project, or pass project_id=null to remove it from its project."
    ),
)
async def set_project(
    svc: WriteService,
    item_id: str,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Assign an item to a project, or clear the assignment."""
    return serialize_item(await svc.set_project(as_item_id(item_id), as_project_id(project_id)))
