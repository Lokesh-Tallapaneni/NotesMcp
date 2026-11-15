"""State mutator operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Depends

from notesmcp.core.dates import parse_when
from notesmcp.core.ids import as_item_id, as_project_id
from notesmcp.operations.serialization import serialize_item
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import ItemResponse

router = APIRouter(prefix="/items", tags=["state"])


# Auto-derived path from the retired @operation decorator:
#   name="set_due" → /api/v1/items/set-due
# HTTP-only (was expose_as_mcp_tool=False, folded into update_item on the MCP surface).
@router.post("/set-due")
async def set_due(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: Annotated[str, Body(embed=True)],
    due: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Set or clear an item's due date."""
    # parse_when(None) → None is the documented clear-due semantics
    return serialize_item(
        await svc.set_due(as_item_id(item_id), parse_when(due, day=svc.local_day, field="due"))
    )


# HTTP-only (folded into update_item on the MCP surface).
@router.post("/set-project")
async def set_project(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: Annotated[str, Body(embed=True)],
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Assign an item to a project, or clear the assignment."""
    return serialize_item(await svc.set_project(as_item_id(item_id), as_project_id(project_id)))


__all__ = ["router"]
