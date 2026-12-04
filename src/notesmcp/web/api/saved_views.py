"""Saved views for the Tasks page (HTTP-only)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import saved_views as service
from notesmcp.web.deps import get_aggregator, needs_scope
from notesmcp.web.schemas import OkResponse, SavedViewResponse, SavedViewsResponse

router = APIRouter(prefix="/saved-views", tags=["views"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def list_views(agg: _Agg) -> SavedViewsResponse:
    """Saved Tasks views, oldest first."""
    return SavedViewsResponse.model_validate({"views": await service.list_views(agg)})


@router.post("", dependencies=[needs_scope("write")])
async def create_view(
    agg: _Agg,
    name: Annotated[str, Body(embed=True)],
    state: Annotated[dict[str, Any], Body(embed=True)],
) -> SavedViewResponse:
    """Save the current filters and grouping under a name."""
    return SavedViewResponse(**await service.create_view(agg, name, state))


@router.delete("/{view_id}", dependencies=[needs_scope("write")])
async def delete_view(agg: _Agg, view_id: str) -> OkResponse:
    """Remove a saved view."""
    await service.delete_view(agg, view_id)
    return OkResponse()


__all__ = ["router"]
