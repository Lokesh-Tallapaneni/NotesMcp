"""Item CRUD operations."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import Body

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.dates import require_when
from notesmcp.registry import operation
from notesmcp.serialization import serialize_item

WriteService = AggregatorService | ItemService


@operation(
    name="get_item",
    description=(
        "Read a single item with expanded relations: project name, tag "
        "names, blocker IDs, and IDs of items this one blocks."
    ),
    path="/api/items/{item_id}",
    methods=("GET",),
)
async def get_item(svc: WriteService, item_id: str) -> dict[str, Any]:
    """Return an item plus its project name, tag names, and dependency edges."""
    view = await svc.get_item(item_id)  # type: ignore[arg-type]
    return {
        "item": serialize_item(view.item),
        "project_name": view.project_name,
        "tag_names": list(view.tag_names),
        "blockers": list(view.blockers),
        "blocked_by": list(view.blocked_by),
        "id": view.item.id,
        "title": view.item.title,
    }


@operation(
    name="add_item",
    description=(
        "Capture a new item (note or task). If 'title' is omitted, it is "
        "derived from the first non-empty line of 'body'. Tags are auto-"
        "created by name (lowercased, dash-case). Returns the created item."
    ),
    path="/api/items",
    methods=("POST",),
)
async def add_item(
    svc: WriteService,
    title: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    is_task: Annotated[bool | None, Body(False, embed=True)] = False,
) -> dict[str, Any]:
    """Create an item; coerce None defaults so the service sees documented defaults."""
    item = await svc.add_item(
        title=title,
        body=body,
        project_id=project_id,  # type: ignore[arg-type]
        tags=list(tags or ()),
        is_task=bool(is_task),
    )
    return serialize_item(item)


@operation(
    name="mark_done",
    description=(
        "Mark a task done. Refuses if the item is a note (not a task) or "
        "has unresolved blocker dependencies. Pass force=true to override "
        "blockers."
    ),
    path="/api/items/{item_id}/done",
    methods=("POST",),
)
async def mark_done(
    svc: WriteService,
    item_id: str,
    force: Annotated[bool | None, Body(False, embed=True)] = False,
) -> dict[str, Any]:
    """Complete a task; honour blockers unless ``force`` is truthy."""
    return serialize_item(await svc.mark_done(item_id, force=bool(force)))  # type: ignore[arg-type]


@operation(
    name="mark_undone",
    description="Re-open a previously completed task.",
    path="/api/items/{item_id}/undone",
    methods=("POST",),
)
async def mark_undone(svc: WriteService, item_id: str) -> dict[str, Any]:
    """Re-open a completed task."""
    return serialize_item(await svc.mark_undone(item_id))  # type: ignore[arg-type]


@operation(
    name="snooze",
    description=(
        "Hide item from default reads until a future time. 'until' accepts "
        "ISO 8601 (e.g. 2026-05-18T09:00:00+00:00) or natural language "
        "(e.g. 'tomorrow 9am')."
    ),
    path="/api/items/{item_id}/snooze",
    methods=("POST",),
)
async def snooze(
    svc: WriteService,
    item_id: str,
    until: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Snooze an item until the parsed ``until`` timestamp."""
    when = require_when("until", until)
    return serialize_item(await svc.snooze(item_id, when))  # type: ignore[arg-type]


@operation(
    name="set_body",
    description="Replace an item's markdown body in one call. Use for note-style edits.",
    path="/api/items/{item_id}/body",
    methods=("PATCH",),
)
async def set_body(
    svc: WriteService,
    item_id: str,
    body: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Replace an item's body in one call."""
    return serialize_item(await svc.set_body(item_id, body))  # type: ignore[arg-type]


@operation(
    name="archive_item",
    description=(
        "Soft-delete (archive) an item. Hidden from default reads; visible "
        "with include_archived=true."
    ),
    path="/api/items/{item_id}/archive",
    methods=("POST",),
)
async def archive_item(svc: WriteService, item_id: str) -> dict[str, Any]:
    """Archive an item; safe-delete that hides it from default reads."""
    await svc.archive_item(item_id)  # type: ignore[arg-type]
    return {"ok": True}


@operation(
    name="update_item",
    description=(
        "Edit an existing item's title/body/is_task. Pass only fields to change. "
        "Returns updated item."
    ),
)
async def update_item(
    svc: WriteService,
    item_id: str,
    title: str | None = None,
    body: str | None = None,
    is_task: bool | None = None,
) -> dict[str, Any]:
    """Edit ``item_id`` in place; only the supplied fields change."""
    item = await svc.update_item(
        item_id,  # type: ignore[arg-type]
        title=title,
        body=body,
        is_task=is_task,
    )
    return serialize_item(item)
