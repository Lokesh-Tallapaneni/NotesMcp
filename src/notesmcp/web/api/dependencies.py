"""Item dependency edges: blocker_id must be done before blocked_id."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Depends

from notesmcp.core.errors import NotFoundError
from notesmcp.core.ids import as_item_id
from notesmcp.services.item_updates import with_expected
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import DependencyResponse

router = APIRouter(prefix="/dependencies", tags=["dependencies"])


@router.post(
    "",
    expose_as_mcp_tool=True,
    summary="Create dependency",
    mcp_description=(
        "Add a dependency: blocker_id must be done before blocked_id (cycles and "
        "self-dependencies are refused; adding twice is idempotent). expected_updated_at "
        "(blocked_id's updated_at as read) makes it a 409 if that item changed since."
    ),
)
async def create_dependency(
    svc: Annotated[WriteService, Depends(get_service)],
    blocker_id: Annotated[str, Body(embed=True)],
    blocked_id: Annotated[str, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> DependencyResponse:
    """Add one dependency edge; 201 with the edge."""
    target, expected = with_expected(svc, expected_updated_at)
    await target.add_dependency(as_item_id(blocker_id), as_item_id(blocked_id), **expected)
    answer_created()
    return DependencyResponse(blocker_id=blocker_id, blocked_id=blocked_id)


@router.delete(
    "/{blocker_id}/{blocked_id}",
    expose_as_mcp_tool=True,
    summary="Delete dependency",
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Remove a dependency (404 when there is none). expected_updated_at: blocked_id's "
        "updated_at as read; 409 if that item changed since."
    ),
    status_code=204,
)
async def delete_dependency(
    svc: Annotated[WriteService, Depends(get_service)],
    blocker_id: str,
    blocked_id: str,
    expected_updated_at: str | None = None,
) -> None:
    """Remove one dependency edge."""
    target, expected = with_expected(svc, expected_updated_at)
    if not await target.remove_dependency(
        as_item_id(blocker_id), as_item_id(blocked_id), **expected
    ):
        raise NotFoundError(f"no dependency of {blocked_id} on {blocker_id}")


__all__ = ["router"]
