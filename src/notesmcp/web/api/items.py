"""Items API — the JSON/MCP CRUD surface and the item page read model.

The HTML block (``/today``, ``/inbox``, ``/project/{id}``, ``/tag/{name}``,
``/search``, ``/source/{name}``) funnels every list view into ``/console`` so
users only ever see one triage view. ``/item/{id}`` renders a single item
with its links, tags, and rendered markdown.

The JSON/MCP block (``/api/v1/items``, ``/api/v1/items/{id}`` and friends) is the
programmatic surface; most handlers carry ``expose_as_mcp_tool=True`` so the
same code answers browsers, curl, and MCP tool calls.
"""

from __future__ import annotations

import json
import logging
from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import parse_when, require_when
from notesmcp.core.ids import as_item_id, as_project_id
from notesmcp.core.models import Item
from notesmcp.operations.serialization import serialize_item, serialize_relationships
from notesmcp.security.scope import require_scope
from notesmcp.services.changes import latest_changes
from notesmcp.services.guards import require_aggregator
from notesmcp.services.inbox import actor_kind, review_status
from notesmcp.services.item_updates import parse_expected, update_item_fields, with_expected
from notesmcp.services.items import item_authors, item_view
from notesmcp.services.pagination import clip_limit
from notesmcp.web.deps import WriteService, get_aggregator, get_service
from notesmcp.web.schemas import (
    CommentResponse,
    CommentsResponse,
    ItemChangeResponse,
    ItemDetailResponse,
    ItemHistoryResponse,
    ItemResponse,
    ItemWriteResponse,
    LastChangeResponse,
    OkResponse,
    RelationshipsResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/items", tags=["items"])


async def _written(svc: WriteService, item: Item, body: str | None) -> ItemWriteResponse:
    """The written item, with a warning for each ``[[Title]]`` in ``body`` left unlinked."""
    warnings = (
        await svc.wikilink_warnings(body) if body and isinstance(svc, AggregatorService) else []
    )
    return ItemWriteResponse(**serialize_item(item).model_dump(), warnings=warnings)


_EXPECTED_HELP = (
    "Pass expected_updated_at (the updated_at you last read) to refuse the change with a 409 "
    "conflict if the item changed since; details.current_updated_at carries the new value."
)


# --- JSON / MCP CRUD surface -----------------------------------------------


@router.get(
    "/{item_id}",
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
        serialize_relationships(await svc.item_relationships(view.item.id), now=svc.local_day.now())
        if isinstance(svc, AggregatorService)
        else None
    )
    last_changed = None
    latest = (await latest_changes(svc, [str(view.item.id)])).get(str(view.item.id))
    if latest is not None:
        last_changed = LastChangeResponse(
            actor=str(latest["actor_label"]),
            actor_kind=actor_kind(latest),
            op=str(latest["op"]),
            at=str(latest["at"]),
        )
    return ItemDetailResponse(
        last_changed=last_changed,
        item=serialize_item(view.item),
        project_name=view.project_name,
        tag_names=list(view.tag_names),
        blockers=[str(b) for b in view.blockers],
        blocked_by=[str(b) for b in view.blocked_by],
        relationships=relationships,
    )


@router.get(
    "/{item_id}/history",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Who changed an item, when, and how (newest first): operation, actor label, "
        "is_agent (made with an agent key), request "
        "id, the field diff and, for an agent's change, its review outcome (review: pending, "
        "accepted, reverted or dismissed). Use it to see what other agents or people did to "
        "an item, or whether the owner kept or reverted your own change."
    ),
)
async def item_history(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    limit: int = 50,
) -> ItemHistoryResponse:
    """The change log of one item."""
    rows = await agg.item_history(as_item_id(item_id), limit=clip_limit(limit))
    return ItemHistoryResponse(
        item_id=item_id,
        changes=[
            ItemChangeResponse(
                op=str(r["op"]),
                actor=str(r["actor_label"]),
                at=str(r["at"]),
                request_id=r.get("request_id"),
                change_id=int(r["id"]),
                review=review_status(r),
                diff=json.loads(r["diff"]) if r["diff"] else None,
                is_agent=bool(r.get("by_agent")),
                actor_kind=actor_kind(r),
                actor_label=str(r["actor_label"]),
            )
            for r in rows
        ],
    )


@router.get(
    "/{item_id}/comments",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Read an item's comment thread from its provider (GitHub issue comments, Azure DevOps "
        "discussion, Notion page comments, Todoist task comments), oldest first. Local notes "
        "have no comments and return an empty list."
    ),
)
async def get_comments(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    limit: int = 50,
) -> CommentsResponse:
    """The remote comment thread for one item."""
    found = await agg.comments(as_item_id(item_id), limit=clip_limit(limit))
    view = await agg.get_item(as_item_id(item_id))
    return CommentsResponse(
        item_id=item_id,
        source=view.item.source,
        comments=[
            CommentResponse(author=c.author, body=c.body, created_at=c.created_at) for c in found
        ],
    )


@router.post(
    "/{item_id}/restore",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Undo archive_item: make an archived item visible in default reads again. " + _EXPECTED_HELP
    ),
)
async def restore_item(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> OkResponse:
    """Un-archive a local item."""
    await agg.restore_item(
        as_item_id(item_id), expected_updated_at=parse_expected(expected_updated_at)
    )
    return OkResponse()


@router.get(
    "/{item_id}/relationships",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Explain where an item sits and why it may be stuck: its parent chain, children with "
        "roll-up progress, what it waits on (open blockers), what it holds up, and the root "
        "blockers (open upstream items that are not waiting on anything). Use it to answer "
        "'what is holding up X?' or 'why is this blocked?'."
    ),
)
async def get_item_relationships(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
) -> RelationshipsResponse:
    """Hierarchy and dependency explanation for one item."""
    return serialize_relationships(
        await agg.item_relationships(as_item_id(item_id)), now=agg.local_day.now()
    )


@router.post(
    "",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Capture a new item (note or task). Arguments: title, body, project_id, tags, is_task, "
        "due, priority, idempotency_key; anything else is refused. If 'title' is omitted, it is "
        "derived from the first non-empty line of 'body'. Tags are auto-"
        "created by name (lowercased, dash-case). 'due' takes ISO 8601 or words ('next "
        "friday') and is stored as the item's due_at. 'priority' is urgent, high, medium or low. "
        "Pass 'idempotency_key' (any unique "
        "string) so "
        "a retried call returns the same item instead of creating a duplicate; keys are "
        "remembered for NOTESMCP_IDEMPOTENCY_TTL_DAYS (default 30 days), and reusing one with "
        "different content is refused with 409. Returns the created item; `warnings` lists "
        "any [[Title]] link in the body that matched no item or several."
    ),
)
async def add_item(
    svc: Annotated[WriteService, Depends(get_service)],
    title: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    is_task: Annotated[bool, Body(False, embed=True)] = False,
    due: Annotated[str | None, Body(None, embed=True)] = None,
    priority: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemWriteResponse:
    """Create an item; a repeated ``idempotency_key`` returns the item the first call made."""
    due_at = parse_when(due, day=svc.local_day, field="due") if due else None
    if idempotency_key is not None or priority is not None:
        what = "idempotency_key" if idempotency_key is not None else "priority"
        item = await require_aggregator(svc, what=what).add_item(
            title=title,
            body=body,
            project_id=as_project_id(project_id),
            tags=list(tags or ()),
            is_task=is_task,
            due_at=due_at,
            idempotency_key=idempotency_key,
            priority=priority,
        )
        return await _written(svc, item, body)
    item = await svc.add_item(
        title=title,
        body=body,
        project_id=as_project_id(project_id),
        tags=list(tags or ()),
        is_task=is_task,
        due_at=due_at,
    )
    return await _written(svc, item, body)


# HTTP-only (folded into complete_item on the MCP surface).
@router.post("/{item_id}/done")
async def mark_done(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    force: Annotated[bool, Body(False, embed=True)] = False,
) -> ItemResponse:
    """Complete a task; honour blockers unless ``force`` is truthy."""
    return serialize_item(await svc.mark_done(as_item_id(item_id), force=force))


# HTTP-only (folded into complete_item on the MCP surface).
@router.post("/{item_id}/undone")
async def mark_undone(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
) -> ItemResponse:
    """Re-open a completed task."""
    return serialize_item(await svc.mark_undone(as_item_id(item_id)))


@router.post(
    "/{item_id}/complete",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Toggle a task's completion. Default marks it done; pass undo=true to "
        "re-open. Marking done refuses a note (non-task) or a task with "
        "unresolved blockers unless force=true. Example: finish task → "
        "{item_id}; reopen → {item_id, undo: true}. " + _EXPECTED_HELP
    ),
)
async def complete_item(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    undo: Annotated[bool, Body(False, embed=True)] = False,
    force: Annotated[bool, Body(False, embed=True)] = False,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Consolidated done/undone toggle (mark_done/mark_undone stay HTTP-only)."""
    iid = as_item_id(item_id)
    target, expected = with_expected(svc, expected_updated_at)
    if undo:
        return serialize_item(await target.mark_undone(iid, **expected))
    return serialize_item(await target.mark_done(iid, force=bool(force), **expected))


@router.post(
    "/{item_id}/snooze",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Hide item from default reads until a future time. 'until' accepts "
        "ISO 8601 (e.g. 2026-05-18T09:00:00+00:00) or natural language "
        "(e.g. 'tomorrow 9am'). " + _EXPECTED_HELP
    ),
)
async def snooze(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    until: Annotated[str, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Snooze an item until the parsed ``until`` timestamp."""
    when = require_when("until", until, day=svc.local_day)
    target, expected = with_expected(svc, expected_updated_at)
    return serialize_item(await target.snooze(as_item_id(item_id), when, **expected))


@router.post(
    "/{item_id}/unsnooze",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Clear an item's snooze so it surfaces in default reads again. "
        "No-op when the item wasn't snoozed. Example: {item_id}. " + _EXPECTED_HELP
    ),
)
async def unsnooze(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Wake a snoozed item immediately."""
    target, expected = with_expected(svc, expected_updated_at)
    return serialize_item(await target.unsnooze(as_item_id(item_id), **expected))


@router.post(
    "/{item_id}/duplicate",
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
@router.patch("/{item_id}/body")
async def set_body(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    body: Annotated[str, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Replace an item's body in one call."""
    expected = parse_expected(expected_updated_at)
    if expected is not None:
        agg = require_aggregator(svc, what="expected_updated_at")
        return serialize_item(
            await agg.set_body(as_item_id(item_id), body, expected_updated_at=expected)
        )
    return serialize_item(await svc.set_body(as_item_id(item_id), body))


# HTTP-only: lets the item page flip one Markdown checkbox without resending the body.
@router.post("/{item_id}/body/task")
async def toggle_body_task(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    line: Annotated[int, Body(embed=True)],
    checked: Annotated[bool, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Set the Markdown task checkbox on a 0-based body line.

    With ``expected_updated_at`` the tick is refused (409) when the note changed since it was read,
    since the line number may then point at another checkbox.
    """
    from notesmcp.services.markdown import toggle_task_line

    expected = parse_expected(expected_updated_at)
    current = (await svc.get_item(as_item_id(item_id))).item
    updated = toggle_task_line(current.body, line, checked)
    if expected is not None:
        agg = require_aggregator(svc, what="expected_updated_at")
        return serialize_item(
            await agg.set_body(as_item_id(item_id), updated, expected_updated_at=expected)
        )
    return serialize_item(await svc.set_body(as_item_id(item_id), updated))


@router.post(
    "/{item_id}/archive",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Soft-delete (archive) an item. Hidden from default reads; visible "
        "with include_archived=true. " + _EXPECTED_HELP
    ),
)
async def archive_item(
    svc: Annotated[WriteService, Depends(get_service)],
    item_id: str,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> OkResponse:
    """Archive an item; safe-delete that hides it from default reads."""
    target, expected = with_expected(svc, expected_updated_at)
    await target.archive_item(as_item_id(item_id), **expected)
    return OkResponse()


# update_item registers on both PATCH (canonical) and POST (deprecation alias).
# The MCP tool rides only the FIRST decorator (PATCH) — otherwise Veloce would
# try to register the same tool name twice.
@router.patch(
    "/{item_id}",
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
        "Returns the updated item; `warnings` lists any [[Title]] link in a new body that "
        "matched no item or several. Example: update the body and add a tag → "
        "{item_id, body: '...', add_tags: ['urgent']}."
    ),
)
@router.post("/{item_id}")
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
) -> ItemWriteResponse:
    """Edit ``item_id`` in place; only the supplied fields change.

    Consolidates the former set_body/set_due/set_project/add_tags/remove_tags
    tools (still available as HTTP routes). Field changes apply in a fixed
    order so the returned item reflects every mutation; each delegates to the
    existing service method, so there is no duplicated business logic.
    """
    require_scope("write")  # an edit that names no field would otherwise reach no guarded call
    item = await update_item_fields(
        svc,
        item_id,
        title=title,
        body=body,
        is_task=is_task,
        due=due,
        project_id=project_id,
        parent_id=parent_id,
        add_tags=add_tags,
        remove_tags=remove_tags,
        clear_due=clear_due,
        clear_project=clear_project,
        expected_updated_at=expected_updated_at,
    )
    return await _written(svc, item, body)


@router.get("/{item_id}/view")
async def api_item_view(
    item_id: str, svc: Annotated[WriteService, Depends(get_service)]
) -> dict[str, Any]:
    """Item, rendered Markdown body, relationships, links and last change in one call."""
    return await item_view(svc, item_id)


@router.post("/authors")
async def api_item_authors(
    svc: Annotated[WriteService, Depends(get_service)],
    ids: Annotated[list[str], Body(embed=True)],
) -> dict[str, dict[str, dict[str, Any]]]:
    """Who created each of up to 200 items (label, and whether an agent key did)."""
    return {"authors": await item_authors(svc, ids)}


__all__ = ["router"]
