"""Saved views for the Tasks page (HTTP-only)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.services import saved_views as service
from notesmcp.web.api._responses import (
    answer_created,
    create_once,
    request_idempotency_key,
)
from notesmcp.web.deps import get_aggregator, needs_scope
from notesmcp.web.schemas import SavedViewResponse, SavedViewsResponse

router = APIRouter(prefix="/saved-views", tags=["views"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("")
async def list_views(agg: _Agg) -> SavedViewsResponse:
    """Saved Tasks views, oldest first; there are never more than one page of them."""
    views = await service.list_views(agg)
    return SavedViewsResponse.model_validate(
        {"items": views, "next_cursor": None, "limit": service.MAX_VIEWS, "total": len(views)}
    )


@router.post("", dependencies=[needs_scope("write")])
async def create_view(
    request: Request,
    agg: _Agg,
    name: Annotated[str, Body(embed=True)],
    state: Annotated[dict[str, Any], Body(embed=True)],
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> SavedViewResponse:
    """Save the current filters and grouping under a name."""

    async def create() -> SavedViewResponse:
        return SavedViewResponse(**await service.create_view(agg, name, state))

    made = await create_once(
        agg,
        SavedViewResponse,
        kind="saved_view",
        key=request_idempotency_key(request, idempotency_key),
        fields={"name": name, "state": state},
        create=create,
        id_of=lambda v: v.id,
    )
    answer_created()
    return made


@router.delete("/{view_id}", dependencies=[needs_scope("write")], status_code=204)
async def delete_view(agg: _Agg, view_id: str) -> None:
    """Remove a saved view."""
    await service.delete_view(agg, view_id)


__all__ = ["router"]
