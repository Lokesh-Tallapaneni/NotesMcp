"""Saved views for the Tasks page (HTTP-only)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ConflictError, NotFoundError, ValidationError
from notesmcp.security.scope import require_scope
from notesmcp.web.deps import get_aggregator

router = APIRouter(tags=["views"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]
MAX_VIEWS = 30
MAX_NAME = 60
TABS = {"all", "overdue", "today", "waiting", "nodue"}
GROUPS = {"project", "status", "due", "none"}
ORDERS = {"default", "due", "priority", "title"}


def _clean_state(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep only the choices the Tasks page understands, and reject values it does not."""
    state: dict[str, Any] = {}
    for key, allowed in (("tab", TABS), ("group", GROUPS), ("order", ORDERS)):
        if key in raw:
            if raw[key] not in allowed:
                raise ValidationError(
                    field=key, reason=f"must be one of {', '.join(sorted(allowed))}"
                )
            state[key] = raw[key]
    for key in ("mine", "showDone"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise ValidationError(field=key, reason="must be true or false")
            state[key] = raw[key]
    for key in ("q", "source"):
        if key in raw:
            if not isinstance(raw[key], str) or len(raw[key]) > 200:
                raise ValidationError(field=key, reason="must be text of at most 200 characters")
            state[key] = raw[key]
    return state


@router.get("/api/saved-views")
async def list_views(agg: _Agg) -> dict[str, list[dict[str, Any]]]:
    """Saved Tasks views, oldest first."""
    return {"views": await agg.cache.list_saved_views()}


@router.post("/api/saved-views")
async def create_view(
    agg: _Agg,
    name: Annotated[str, Body(embed=True)],
    state: Annotated[dict[str, Any], Body(embed=True)],
) -> dict[str, Any]:
    """Save the current filters and grouping under a name."""
    require_scope("write")
    clean = name.strip()
    if not clean:
        raise ValidationError(field="name", reason="a view needs a name")
    if len(clean) > MAX_NAME:
        raise ValidationError(field="name", reason=f"a name is at most {MAX_NAME} characters")
    if len(await agg.cache.list_saved_views()) >= MAX_VIEWS:
        raise ValidationError(field="name", reason=f"at most {MAX_VIEWS} saved views")
    saved = await agg.cache.save_view(clean, _clean_state(state))
    if saved is None:
        raise ConflictError(f"a view named {clean!r} already exists")
    return saved


@router.delete("/api/saved-views/{view_id}")
async def delete_view(agg: _Agg, view_id: str) -> dict[str, bool]:
    """Remove a saved view."""
    require_scope("write")
    if not await agg.cache.delete_saved_view(view_id):
        raise NotFoundError(f"saved view not found: {view_id}")
    return {"ok": True}


__all__ = ["router"]
