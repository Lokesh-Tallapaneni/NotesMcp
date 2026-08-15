"""Item CRUD operations."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.dates import parse_when, require_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id, as_project_id
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_item

WriteService = AggregatorService | ItemService

router = APIRouter(tags=["items"])


@router.get(
    "/api/items/{item_id}",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Read a single item with expanded relations: project name, tag "
        "names, blocker IDs, and IDs of items this one blocks."
    ),
)
async def get_item(request: Request, item_id: str) -> dict[str, Any]:
    """Return an item plus its project name, tag names, and dependency edges."""
    svc: WriteService = request.app.state.service
    view = await svc.get_item(as_item_id(item_id))
    return {
        "item": serialize_item(view.item),
        "project_name": view.project_name,
        "tag_names": list(view.tag_names),
        "blockers": list(view.blockers),
        "blocked_by": list(view.blocked_by),
        "id": view.item.id,
        "title": view.item.title,
    }


@router.post(
    "/api/items",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Capture a new item (note or task). If 'title' is omitted, it is "
        "derived from the first non-empty line of 'body'. Tags are auto-"
        "created by name (lowercased, dash-case). Returns the created item."
    ),
)
async def add_item(
    request: Request,
    title: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    is_task: Annotated[bool | None, Body(False, embed=True)] = False,
) -> dict[str, Any]:
    """Create an item; coerce None defaults so the service sees documented defaults."""
    svc: WriteService = request.app.state.service
    item = await svc.add_item(
        title=title,
        body=body,
        project_id=as_project_id(project_id),
        tags=list(tags or ()),
        is_task=bool(is_task),
    )
    return serialize_item(item)


# HTTP-only (folded into complete_item on the MCP surface).
@router.post("/api/items/{item_id}/done")
async def mark_done(
    request: Request,
    item_id: str,
    force: Annotated[bool | None, Body(False, embed=True)] = False,
) -> dict[str, Any]:
    """Complete a task; honour blockers unless ``force`` is truthy."""
    svc: WriteService = request.app.state.service
    return serialize_item(await svc.mark_done(as_item_id(item_id), force=bool(force)))


# HTTP-only (folded into complete_item on the MCP surface).
@router.post("/api/items/{item_id}/undone")
async def mark_undone(request: Request, item_id: str) -> dict[str, Any]:
    """Re-open a completed task."""
    svc: WriteService = request.app.state.service
    return serialize_item(await svc.mark_undone(as_item_id(item_id)))


@router.post(
    "/api/items/{item_id}/complete",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Toggle a task's completion. Default marks it done; pass undo=true to "
        "re-open. Marking done refuses a note (non-task) or a task with "
        "unresolved blockers unless force=true. Example: finish task → "
        "{item_id}; reopen → {item_id, undo: true}."
    ),
)
async def complete_item(
    request: Request,
    item_id: str,
    undo: Annotated[bool, Body(False, embed=True)] = False,
    force: Annotated[bool, Body(False, embed=True)] = False,
) -> dict[str, Any]:
    """Consolidated done/undone toggle (mark_done/mark_undone stay HTTP-only)."""
    svc: WriteService = request.app.state.service
    iid = as_item_id(item_id)
    if undo:
        return serialize_item(await svc.mark_undone(iid))
    return serialize_item(await svc.mark_done(iid, force=bool(force)))


@router.post(
    "/api/items/{item_id}/snooze",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Hide item from default reads until a future time. 'until' accepts "
        "ISO 8601 (e.g. 2026-05-18T09:00:00+00:00) or natural language "
        "(e.g. 'tomorrow 9am')."
    ),
)
async def snooze(
    request: Request,
    item_id: str,
    until: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Snooze an item until the parsed ``until`` timestamp."""
    svc: WriteService = request.app.state.service
    when = require_when("until", until)
    return serialize_item(await svc.snooze(as_item_id(item_id), when))


# HTTP-only PATCH (folded into update_item on the MCP surface).
@router.patch("/api/items/{item_id}/body")
async def set_body(
    request: Request,
    item_id: str,
    body: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Replace an item's body in one call."""
    svc: WriteService = request.app.state.service
    return serialize_item(await svc.set_body(as_item_id(item_id), body))


@router.post(
    "/api/items/{item_id}/archive",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Soft-delete (archive) an item. Hidden from default reads; visible "
        "with include_archived=true."
    ),
)
async def archive_item(request: Request, item_id: str) -> dict[str, Any]:
    """Archive an item; safe-delete that hides it from default reads."""
    svc: WriteService = request.app.state.service
    await svc.archive_item(as_item_id(item_id))
    return {"ok": True}


# update_item registers on both PATCH (canonical) and POST (deprecation alias).
# The MCP tool rides only the FIRST decorator (PATCH) — otherwise Veloce would
# try to register the same tool name twice.
@router.patch(
    "/api/items/{item_id}",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Edit an existing item. Pass only the fields to change:\n"
        "- title / body / is_task: core fields\n"
        "- due: ISO 8601 or natural language ('next friday'); pass \"\" to clear\n"
        '- project_id: move to a project; pass "" to clear\n'
        "- add_tags / remove_tags: tag names (lowercased, auto-created)\n"
        "Returns the updated item. Example: update the body and add a tag → "
        "{item_id, body: '...', add_tags: ['urgent']}."
    ),
)
@router.post("/api/items/{item_id}")
async def update_item(
    request: Request,
    item_id: str,
    title: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    is_task: Annotated[bool | None, Body(None, embed=True)] = None,
    due: Annotated[str | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    add_tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove_tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    clear_due: Annotated[bool, Body(False, embed=True)] = False,
    clear_project: Annotated[bool, Body(False, embed=True)] = False,
) -> dict[str, Any]:
    """Edit ``item_id`` in place; only the supplied fields change.

    Consolidates the former set_body/set_due/set_project/add_tags/remove_tags
    tools (still available as HTTP routes). Field changes apply in a fixed
    order so the returned item reflects every mutation; each delegates to the
    existing service method, so there is no duplicated business logic.
    """
    svc: WriteService = request.app.state.service
    iid = as_item_id(item_id)
    # Empty string on due / project_id = "clear this field", per the tool
    # description. Sugar for the explicit clear_due / clear_project booleans.
    if due == "":
        clear_due = True
        due = None
    if project_id == "":
        clear_project = True
        project_id = None
    # Only call svc.update_item when a core field actually changed. Otherwise
    # a tag-only edit against a remote item raises ReadOnlyError, and on
    # ItemService it bumps updated_at spuriously (breaks order_by=updated).
    item = None
    if title is not None or body is not None or is_task is not None:
        item = await svc.update_item(iid, title=title, body=body, is_task=is_task)
    if due is not None or clear_due:
        if clear_due:
            parsed_due = None
        else:
            try:
                parsed_due = parse_when(due)
            except ValueError as exc:
                raise ValidationError(field="due", reason=str(exc)) from exc
        item = await svc.set_due(iid, parsed_due)
    if project_id is not None or clear_project:
        item = await svc.set_project(iid, None if clear_project else as_project_id(project_id))
    if add_tags:
        item = await svc.add_tags(iid, list(add_tags))
    if remove_tags:
        item = await svc.remove_tags(iid, list(remove_tags))
    if item is None:
        # Caller passed nothing that actually changes the row — return the
        # current state so serialize_item always has an Item to work with.
        item = (await svc.get_item(iid)).item
    return serialize_item(item)


__all__ = ["router"]
