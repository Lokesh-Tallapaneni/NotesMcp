"""Item dependency-edge operations."""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.core.ids import as_item_id
from notesmcp.services.item_updates import with_expected
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import OkResponse

router = APIRouter(prefix="/dependencies", tags=["dependencies"])


# HTTP-only (folded into manage_dependency on the MCP surface).
@router.post("/add")
async def add_dependency(
    svc: Annotated[WriteService, Depends(get_service)],
    blocker_id: Annotated[str, Body(embed=True)],
    blocked_id: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Record that ``blocker_id`` blocks ``blocked_id``."""
    await svc.add_dependency(as_item_id(blocker_id), as_item_id(blocked_id))
    return OkResponse()


# HTTP-only (folded into manage_dependency on the MCP surface).
@router.post("/remove")
async def remove_dependency(
    svc: Annotated[WriteService, Depends(get_service)],
    blocker_id: Annotated[str, Body(embed=True)],
    blocked_id: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Remove a previously recorded blocker→blocked edge."""
    await svc.remove_dependency(as_item_id(blocker_id), as_item_id(blocked_id))
    return OkResponse()


@router.post(
    "/manage",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Add or remove a blocker→blocked dependency edge.\n"
        "- action=add: record that blocker_id must be done before blocked_id "
        "(rejects cycles and self-dependencies)\n"
        "- action=remove: delete the edge\n"
        "Example: {action: 'add', blocker_id: 'A', blocked_id: 'B'}. Pass "
        "expected_updated_at (blocked_id's updated_at as you last read it) to refuse the change "
        "with a 409 conflict if that item changed since."
    ),
)
async def manage_dependency(
    svc: Annotated[WriteService, Depends(get_service)],
    action: Annotated[Literal["add", "remove"], Body(embed=True)],
    blocker_id: Annotated[str, Body(embed=True)],
    blocked_id: Annotated[str, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> OkResponse:
    """Consolidated dependency edge tool (add/remove_dependency stay HTTP-only)."""
    a, b = as_item_id(blocker_id), as_item_id(blocked_id)
    target, expected = with_expected(svc, expected_updated_at)
    if action == "add":
        await target.add_dependency(a, b, **expected)
    else:  # action == "remove" — Literal narrows the exhaustive set.
        await target.remove_dependency(a, b, **expected)
    return OkResponse()


__all__ = ["router"]
