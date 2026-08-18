"""Item dependency-edge operations."""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.core.ids import as_item_id
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import OkResponse

router = APIRouter(tags=["dependencies"])


# HTTP-only (folded into manage_dependency on the MCP surface).
@router.post("/api/add-dependency")
async def add_dependency(
    svc: Annotated[WriteService, Depends(get_service)],
    blocker_id: Annotated[str, Body(embed=True)],
    blocked_id: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Record that ``blocker_id`` blocks ``blocked_id``."""
    await svc.add_dependency(as_item_id(blocker_id), as_item_id(blocked_id))
    return OkResponse()


# HTTP-only (folded into manage_dependency on the MCP surface).
@router.post("/api/remove-dependency")
async def remove_dependency(
    svc: Annotated[WriteService, Depends(get_service)],
    blocker_id: Annotated[str, Body(embed=True)],
    blocked_id: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Remove a previously recorded blocker→blocked edge."""
    await svc.remove_dependency(as_item_id(blocker_id), as_item_id(blocked_id))
    return OkResponse()


@router.post(
    "/api/manage-dependency",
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
    svc: Annotated[WriteService, Depends(get_service)],
    action: Annotated[Literal["add", "remove"], Body(embed=True)],
    blocker_id: Annotated[str, Body(embed=True)],
    blocked_id: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Consolidated dependency edge tool (add/remove_dependency stay HTTP-only)."""
    a, b = as_item_id(blocker_id), as_item_id(blocked_id)
    if action == "add":
        await svc.add_dependency(a, b)
    else:  # action == "remove" — Literal narrows the exhaustive set.
        await svc.remove_dependency(a, b)
    return OkResponse()


__all__ = ["router"]
