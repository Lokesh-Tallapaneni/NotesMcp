"""Saved Tasks views: a name plus the filters and grouping chosen on the page."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import ConflictError, NotFoundError, ValidationError
from notesmcp.core.models import require_text

MAX_VIEWS = limits.MAX_SAVED_VIEWS
MAX_NAME = limits.MAX_SAVED_VIEW_NAME_CHARS
TABS = {"all", "overdue", "today", "waiting", "nodue"}
GROUPS = {"project", "status", "due", "none"}
ORDERS = {"default", "due", "priority", "title"}


def _clean_state(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep only the choices the Tasks page understands, and reject values it does not."""
    if not isinstance(raw, dict):
        raise ValidationError(field="state", reason="must be an object")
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


async def list_views(agg: AggregatorService) -> list[dict[str, Any]]:
    """Saved views, oldest first."""
    return await agg.cache.list_saved_views()


async def create_view(agg: AggregatorService, name: str, state: dict[str, Any]) -> dict[str, Any]:
    """Validate and store a view."""
    clean = require_text(name, "name").strip()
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


async def delete_view(agg: AggregatorService, view_id: str) -> None:
    """Remove a view."""
    if not await agg.cache.delete_saved_view(view_id):
        raise NotFoundError(f"saved view not found: {view_id}")
