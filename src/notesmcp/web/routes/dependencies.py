"""Item dependency-edge operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.core.services import ItemService
from notesmcp.web.schemas import OkResponse

WriteService = AggregatorService | ItemService

router = APIRouter(tags=["dependencies"])


# HTTP-only (folded into manage_dependency on the MCP surface).
@router.post("/api/add-dependency", response_model=OkResponse)
async def add_dependency(
    request: Request,
    blocker_id: str,
    blocked_id: str,
) -> OkResponse:
    """Record that ``blocker_id`` blocks ``blocked_id``."""
    svc: WriteService = request.app.state.service
    await svc.add_dependency(as_item_id(blocker_id), as_item_id(blocked_id))
    return OkResponse()


# HTTP-only (folded into manage_dependency on the MCP surface).
@router.post("/api/remove-dependency", response_model=OkResponse)
async def remove_dependency(
    request: Request,
    blocker_id: str,
    blocked_id: str,
) -> OkResponse:
    """Remove a previously recorded blocker→blocked edge."""
    svc: WriteService = request.app.state.service
    await svc.remove_dependency(as_item_id(blocker_id), as_item_id(blocked_id))
    return OkResponse()


@router.post(
    "/api/manage-dependency",
    response_model=OkResponse,
    expose_as_mcp_tool=True,
    mcp_description=(
        "Add or remove a blocker→blocked dependency edge.\n"
        "- action=add: record that blocker_id must be done before blocked_id "
        "(rejects cycles and self-dependencies)\n"
        "- action=remove: delete the edge\n"
        "Example: {action: 'add', blocker_id: 'A', blocked_id: 'B'}."
    ),
)
async def manage_dependency(
    request: Request,
    action: str,
    blocker_id: Annotated[str, Body(embed=True)],
    blocked_id: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Consolidated dependency edge tool (add/remove_dependency stay HTTP-only)."""
    svc: WriteService = request.app.state.service
    a, b = as_item_id(blocker_id), as_item_id(blocked_id)
    if action == "add":
        await svc.add_dependency(a, b)
    elif action == "remove":
        await svc.remove_dependency(a, b)
    else:
        raise ValidationError(field="action", reason="must be one of add|remove")
    return OkResponse()


__all__ = ["router"]
