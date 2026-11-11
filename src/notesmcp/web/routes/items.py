"""Items surface — HTML pages, redirect shims, and the JSON/MCP CRUD API.

The HTML block (``/today``, ``/inbox``, ``/project/{id}``, ``/tag/{name}``,
``/search``, ``/source/{name}``) funnels every list view into ``/console`` so
users only ever see one triage view. ``/item/{id}`` renders a single item
with its links, tags, and rendered markdown.

The JSON/MCP block (``/api/items``, ``/api/items/{id}`` and friends) is the
programmatic surface; most handlers carry ``expose_as_mcp_tool=True`` so the
same code answers browsers, curl, and MCP tool calls.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Any
from urllib.parse import urlencode

from veloce import APIRouter, Body, Depends, RedirectResponse, Request, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import parse_when, require_when
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import as_item_id, as_project_id
from notesmcp.core.models import LinkType
from notesmcp.core.wikilinks import extract_wikilink_titles
from notesmcp.operations.serialization import serialize_item, serialize_relationships
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.guards import require_aggregator
from notesmcp.web.pagination import clip_limit
from notesmcp.web.schemas import (
    ItemChangeResponse,
    ItemDetailResponse,
    ItemHistoryResponse,
    ItemResponse,
    LastChangeResponse,
    OkResponse,
    RelationshipsResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["items"])


# --- HTML list-view redirects ----------------------------------------------


def _console_redirect(
    scope: str = "today",
    *,
    source: str | None = None,
    project_id: str | None = None,
    tag: str | None = None,
    q: str | None = None,
) -> RedirectResponse:
    """All list views funnel into /console — one triage interaction model."""
    params = {"scope": scope}
    for key, value in (("source", source), ("project_id", project_id), ("tag", tag), ("q", q)):
        if value:
            params[key] = value
    return RedirectResponse("/console?" + urlencode(params), status_code=307)


@router.get("/today")
async def today(request: Request, source: str | None = None) -> RedirectResponse:
    """Legacy /today URL — 307 to the console with scope=today."""
    return _console_redirect("today", source=source)


@router.get("/inbox")
async def inbox(request: Request, source: str | None = None) -> RedirectResponse:
    """Legacy /inbox URL — 307 to the console with scope=inbox."""
    return _console_redirect("inbox", source=source)


@router.get("/project/{project_id}")
async def project(request: Request, project_id: str, source: str | None = None) -> RedirectResponse:
    """Legacy /project/{id} URL — 307 to the console filtered to that project."""
    return _console_redirect("today", project_id=project_id, source=source)


@router.get("/tag/{name}")
async def tag(request: Request, name: str, source: str | None = None) -> RedirectResponse:
    """Legacy /tag/{name} URL — 307 to the console filtered to that tag."""
    return _console_redirect("today", tag=name, source=source)


@router.get("/search")
async def search(request: Request, q: str = "", source: str | None = None) -> RedirectResponse:
    """Search is the console with a query bound. Redirect for consistency.

    Users get the rank column, filter chips, drawer, keyboard nav, and the
    KPI rail for free — one view, one interaction model. The old /search
    view rendering index.html is retired to avoid two ways to do the same
    thing.
    """
    return _console_redirect("today", source=source, q=q)


@router.get("/source/{name}")
async def source_page(request: Request, name: str) -> RedirectResponse:
    """Source-scoped view is the console with the source filter bound."""
    return _console_redirect("today", source=name)


# --- Single-item HTML detail page ------------------------------------------


async def _item_refs(svc: WriteService, ids: Any) -> list[dict[str, Any]]:
    """Resolve dependency ids to title + done so the page never shows raw ULIDs."""
    refs: list[dict[str, Any]] = []
    for ref_id in ids:
        try:
            ref = (await svc.get_item(ref_id)).item
        except NotFoundError:
            refs.append({"id": str(ref_id), "title": str(ref_id), "done": False})
            continue
        refs.append({"id": str(ref.id), "title": ref.title, "done": ref.done})
    return refs


@router.get("/item/{item_id}")
async def item_page(
    request: Request,
    item_id: str,
    svc: Annotated[WriteService, Depends(get_service)],
) -> Response:
    """Full-page HTML view for a single item — title, body, tags, dependency edges, links."""
    from notesmcp.web.markdown import render_markdown

    view = await svc.get_item(item_id)  # type: ignore[arg-type]
    if isinstance(svc, AggregatorService):
        links = await svc.list_links(item_id)
        raw = await svc.cache.get_item_row(item_id)
    else:
        links = {"outgoing": [], "incoming": []}
        raw = None
    source = str(raw.get("source") or "local") if raw else "local"
    multi_source = isinstance(svc, AggregatorService) and len(svc.sources) > 1
    rels = None
    last_change: dict[str, Any] | None = None
    wikilinks: dict[str, list[str]] | None = None
    if isinstance(svc, AggregatorService):
        last_change = (await svc.cache.latest_changes([item_id])).get(item_id)
        rels = await svc.item_relationships(view.item.id)
        wikilinks = await svc.resolve_titles(extract_wikilink_titles(view.item.body))
    external_url = str(raw.get("external_url") or "") if raw else ""
    meta: dict[str, Any] = {}
    if raw and raw.get("raw_payload"):
        try:
            parsed = json.loads(str(raw["raw_payload"]))
            if isinstance(parsed, dict):
                meta = parsed
        except json.JSONDecodeError:
            logger.warning("item_raw_payload_invalid_json", extra={"item_id": item_id})
    resp: Response = request.app.state.templates.TemplateResponse(
        "item.html",
        {
            "item": view.item,
            "project_name": view.project_name,
            "tag_names": view.tag_names,
            "blockers": await _item_refs(svc, view.blockers),
            "blocked_by": await _item_refs(svc, view.blocked_by),
            "multi_source": multi_source,
            "rendered_body": render_markdown(view.item.body, wikilinks),
            "rels": rels,
            "last_change": last_change,
            "links": links,
            "link_types": list(LinkType),
            "source": source,
            "external_url": external_url,
            "meta": meta,
        },
    )
    return resp


# --- JSON / MCP CRUD surface -----------------------------------------------


@router.get(
    "/api/items/{item_id}",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Read a single item with expanded relations: project name, tag "
        "names, blocker IDs, and IDs of items this one blocks."
    ),
)
async def get_item(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
) -> ItemDetailResponse:
    """Return an item plus its project name, tag names, and dependency edges."""
    view = await svc.get_item(as_item_id(item_id))
    relationships = (
        serialize_relationships(await svc.item_relationships(view.item.id))
        if isinstance(svc, AggregatorService)
        else None
    )
    last_changed = None
    if isinstance(svc, AggregatorService):
        latest = (await svc.cache.latest_changes([str(view.item.id)])).get(str(view.item.id))
        if latest is not None:
            last_changed = LastChangeResponse(
                actor=str(latest["actor_label"]), op=str(latest["op"]), at=str(latest["at"])
            )
    return ItemDetailResponse(
        last_changed=last_changed,
        item=serialize_item(view.item),
        project_name=view.project_name,
        tag_names=list(view.tag_names),
        blockers=[str(b) for b in view.blockers],
        blocked_by=[str(b) for b in view.blocked_by],
        id=str(view.item.id),
        title=view.item.title,
        relationships=relationships,
    )


@router.get(
    "/api/items/{item_id}/history",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Who changed an item, when, and how (newest first): operation, actor label and "
        "request id. Use it to see what other agents or people did to an item."
    ),
)
async def item_history(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    limit: int = 50,
) -> ItemHistoryResponse:
    """The change log of one item."""
    agg = require_aggregator(svc, what="item history")
    rows = await agg.item_history(as_item_id(item_id), limit=clip_limit(limit))
    return ItemHistoryResponse(
        item_id=item_id,
        changes=[
            ItemChangeResponse(
                op=str(r["op"]),
                actor=str(r["actor_label"]),
                at=str(r["at"]),
                request_id=r.get("request_id"),
            )
            for r in rows
        ],
    )


@router.post(
    "/api/items/{item_id}/restore",
    expose_as_mcp_tool=True,
    mcp_description="Undo archive_item: make an archived item visible in default reads again.",
)
async def restore_item(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
) -> OkResponse:
    """Un-archive a local item."""
    await require_aggregator(svc, what="restore").restore_item(as_item_id(item_id))
    return OkResponse()


@router.get(
    "/api/items/{item_id}/relationships",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Explain where an item sits and why it may be stuck: its parent chain, children with "
        "roll-up progress, what it waits on (open blockers), what it holds up, and the root "
        "blockers (open upstream items that are not waiting on anything). Use it to answer "
        "'what is holding up X?' or 'why is this blocked?'."
    ),
)
async def get_item_relationships(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
) -> RelationshipsResponse:
    """Hierarchy and dependency explanation for one item."""
    agg = require_aggregator(svc, what="item relationships")
    return serialize_relationships(await agg.item_relationships(as_item_id(item_id)))


def _parse_expected(value: str | None) -> datetime | None:
    """Parse the caller's ``expected_updated_at`` (ISO 8601); bad input is a validation error."""
    if value is None or value == "":
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(field="expected_updated_at", reason="must be ISO 8601") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@router.post(
    "/api/items",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Capture a new item (note or task). If 'title' is omitted, it is "
        "derived from the first non-empty line of 'body'. Tags are auto-"
        "created by name (lowercased, dash-case). Pass 'idempotency_key' (any unique string) so "
        "a retried call returns the same item instead of creating a duplicate. Returns the "
        "created item."
    ),
)
async def add_item(
    svc: Annotated[WriteService, Depends(get_service)],
    title: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    is_task: Annotated[bool, Body(False, embed=True)] = False,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Create an item; a repeated ``idempotency_key`` returns the item the first call made."""
    if idempotency_key is not None:
        item = await require_aggregator(svc, what="idempotency_key").add_item(
            title=title,
            body=body,
            project_id=as_project_id(project_id),
            tags=list(tags or ()),
            is_task=is_task,
            idempotency_key=idempotency_key,
        )
        return serialize_item(item)
    item = await svc.add_item(
        title=title,
        body=body,
        project_id=as_project_id(project_id),
        tags=list(tags or ()),
        is_task=is_task,
    )
    return serialize_item(item)


# HTTP-only (folded into complete_item on the MCP surface).
@router.post("/api/items/{item_id}/done")
async def mark_done(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    force: Annotated[bool, Body(False, embed=True)] = False,
) -> ItemResponse:
    """Complete a task; honour blockers unless ``force`` is truthy."""
    return serialize_item(await svc.mark_done(as_item_id(item_id), force=force))


# HTTP-only (folded into complete_item on the MCP surface).
@router.post("/api/items/{item_id}/undone")
async def mark_undone(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
) -> ItemResponse:
    """Re-open a completed task."""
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
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    undo: Annotated[bool, Body(False, embed=True)] = False,
    force: Annotated[bool, Body(False, embed=True)] = False,
) -> ItemResponse:
    """Consolidated done/undone toggle (mark_done/mark_undone stay HTTP-only)."""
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
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    until: Annotated[str, Body(embed=True)],
) -> ItemResponse:
    """Snooze an item until the parsed ``until`` timestamp."""
    when = require_when("until", until)
    return serialize_item(await svc.snooze(as_item_id(item_id), when))


@router.post(
    "/api/items/{item_id}/unsnooze",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Clear an item's snooze so it surfaces in default reads again. "
        "No-op when the item wasn't snoozed. Example: {item_id}."
    ),
)
async def unsnooze(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
) -> ItemResponse:
    """Wake a snoozed item immediately."""
    return serialize_item(await svc.unsnooze(as_item_id(item_id)))


@router.post(
    "/api/items/{item_id}/duplicate",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Clone an item into a fresh copy. Copies title (with a ' (copy)' "
        "suffix), body, tags, project, and task/note flag. Skips done state, "
        "due_at, snoozed_until, dependencies, and links. Cross-source items "
        "clone to a local copy; the original stays untouched. Returns the "
        "new item. Example: {item_id}."
    ),
)
async def duplicate(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    title_suffix: Annotated[str, Body(" (copy)", embed=True)] = " (copy)",
) -> ItemResponse:
    """Clone the given item's editable fields into a new local item."""
    return serialize_item(await svc.duplicate_item(as_item_id(item_id), title_suffix=title_suffix))


# HTTP-only PATCH (folded into update_item on the MCP surface).
@router.patch("/api/items/{item_id}/body")
async def set_body(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    body: Annotated[str, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Replace an item's body in one call."""
    expected = _parse_expected(expected_updated_at)
    if expected is not None:
        agg = require_aggregator(svc, what="expected_updated_at")
        return serialize_item(
            await agg.set_body(as_item_id(item_id), body, expected_updated_at=expected)
        )
    return serialize_item(await svc.set_body(as_item_id(item_id), body))


# HTTP-only: lets the item page flip one Markdown checkbox without resending the body.
@router.post("/api/items/{item_id}/body/task")
async def toggle_body_task(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    line: Annotated[int, Body(embed=True)],
    checked: Annotated[bool, Body(embed=True)],
) -> ItemResponse:
    """Set the Markdown task checkbox on a 0-based body line."""
    from notesmcp.web.markdown import toggle_task_line

    current = (await svc.get_item(as_item_id(item_id))).item
    updated = toggle_task_line(current.body, line, checked)
    return serialize_item(await svc.set_body(as_item_id(item_id), updated))


@router.post(
    "/api/items/{item_id}/archive",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Soft-delete (archive) an item. Hidden from default reads; visible "
        "with include_archived=true."
    ),
)
async def archive_item(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
) -> OkResponse:
    """Archive an item; safe-delete that hides it from default reads."""
    await svc.archive_item(as_item_id(item_id))
    return OkResponse()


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
        '- parent_id: nest under another item (single parent); pass "" to clear\n'
        "- expected_updated_at: the item's updated_at you last read; the edit is refused with a "
        "409 conflict if someone else changed the item since\n"
        "- add_tags / remove_tags: tag names (lowercased, auto-created)\n"
        "Returns the updated item. Example: update the body and add a tag → "
        "{item_id, body: '...', add_tags: ['urgent']}."
    ),
)
@router.post("/api/items/{item_id}")
async def update_item(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    title: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    is_task: Annotated[bool | None, Body(None, embed=True)] = None,
    due: Annotated[str | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
    add_tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove_tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    clear_due: Annotated[bool, Body(False, embed=True)] = False,
    clear_project: Annotated[bool, Body(False, embed=True)] = False,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Edit ``item_id`` in place; only the supplied fields change.

    Consolidates the former set_body/set_due/set_project/add_tags/remove_tags
    tools (still available as HTTP routes). Field changes apply in a fixed
    order so the returned item reflects every mutation; each delegates to the
    existing service method, so there is no duplicated business logic.
    """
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
    expected = _parse_expected(expected_updated_at)
    if expected is not None:
        # Verify against the current row up front so a stale caller changes nothing at all.
        agg = require_aggregator(svc, what="expected_updated_at")
        if title is None and body is None and is_task is None:
            await agg.update_item(iid, expected_updated_at=expected)
        else:
            item = await agg.update_item(
                iid, title=title, body=body, is_task=is_task, expected_updated_at=expected
            )
    elif title is not None or body is not None or is_task is not None:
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
    if parent_id is not None:
        await require_aggregator(svc, what="parent_id").set_parent(
            iid, as_item_id(parent_id) if parent_id else None
        )
        item = None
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
