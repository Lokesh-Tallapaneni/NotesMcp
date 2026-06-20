"""State mutator operations."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.dates import parse_when
from notesmcp.registry import operation
from notesmcp.serialization import serialize_item

WriteService = AggregatorService | ItemService


@operation(
    name="set_due",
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
    return serialize_item(await svc.set_due(item_id, parse_when(due)))  # type: ignore[arg-type]


@operation(
    name="set_project",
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
    return serialize_item(await svc.set_project(item_id, project_id))  # type: ignore[arg-type]
