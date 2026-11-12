"""Saved views for the Tasks page (HTTP-only)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import require_scope
from notesmcp.services import saved_views as service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/saved-views", tags=["views"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def list_views(agg: _Agg) -> dict[str, list[dict[str, Any]]]:
    """Saved Tasks views, oldest first."""
    return {"views": await service.list_views(agg)}


@router.post("")
async def create_view(
    agg: _Agg,
    name: Annotated[str, Body(embed=True)],
    state: Annotated[dict[str, Any], Body(embed=True)],
) -> dict[str, Any]:
    """Save the current filters and grouping under a name."""
    require_scope("write")
    return await service.create_view(agg, name, state)


@router.delete("/{view_id}")
async def delete_view(agg: _Agg, view_id: str) -> dict[str, bool]:
    """Remove a saved view."""
    require_scope("write")
    await service.delete_view(agg, view_id)
    return {"ok": True}


__all__ = ["router"]
