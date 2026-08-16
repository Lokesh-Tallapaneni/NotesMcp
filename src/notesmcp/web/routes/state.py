"""State mutator operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.dates import parse_when
from notesmcp.core.ids import as_item_id, as_project_id
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_item
from notesmcp.web.schemas import ItemResponse

WriteService = AggregatorService | ItemService

router = APIRouter(tags=["state"])


# Auto-derived path from the retired @operation decorator:
#   name="set_due" → /api/set-due
# HTTP-only (was expose_as_mcp_tool=False, folded into update_item on the MCP surface).
@router.post("/api/set-due")
async def set_due(
    request: Request,
    item_id: Annotated[str, Body(embed=True)],
    due: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Set or clear an item's due date."""
    svc: WriteService = request.app.state.service
    # parse_when(None) → None is the documented clear-due semantics
    return serialize_item(await svc.set_due(as_item_id(item_id), parse_when(due)))


# HTTP-only (folded into update_item on the MCP surface).
@router.post("/api/set-project")
async def set_project(
    request: Request,
    item_id: Annotated[str, Body(embed=True)],
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Assign an item to a project, or clear the assignment."""
    svc: WriteService = request.app.state.service
    return serialize_item(await svc.set_project(as_item_id(item_id), as_project_id(project_id)))


__all__ = ["router"]
