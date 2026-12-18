"""Items API: read, history, create, edit and duplicate items (most routes are also MCP tools)."""

from __future__ import annotations

import json
import logging
from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.change_log import actor_kind
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id, as_project_id
from notesmcp.core.models import Item
from notesmcp.core.paths import item_url
from notesmcp.services.catalog import item_can
from notesmcp.services.guards import require_source
from notesmcp.services.inbox import review_status
from notesmcp.services.item_updates import (
    fields_to_clear,
    parse_expected,
    update_item_fields,
)
from notesmcp.services.item_updates import toggle_body_task as toggle_body_task_line
from notesmcp.services.items import item_authors, item_detail, item_view
from notesmcp.services.pagination import (
    clip_limit,
    keyset_page,
    query_fingerprint,
    read_after_id,
)
from notesmcp.web.api._responses import (
    answer_created,
    create_once,
    expected_version,
    request_idempotency_key,
    send_etag,
    sent_fields,
    version_checked,
)
from notesmcp.web.deps import Agg, Flag, needs_scope, read_flag
from notesmcp.web.schemas import (
    ItemAuthorsResponse,
    ItemChangeResponse,
    ItemDetailResponse,
    ItemHistoryResponse,
    ItemResponse,
    ItemViewResponse,
    LastChangeResponse,
    RelationshipsResponse,
)
from notesmcp.web.serialization import serialize_relationships, serialize_rows

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/items", tags=["items"])
ui_router = APIRouter(prefix="/items", tags=["items"])
routers = (router,)
ui_routers = (ui_router,)


async def _written(
    svc: AggregatorService, item: Item, body: str | None, notes: list[str] | None = None
) -> ItemResponse:
    """The written item, with a warning for each ``[[Title]]`` in ``body`` left unlinked."""
    warnings = (await svc.wikilink_warnings(body) if body else []) + (notes or [])
    [row] = await serialize_rows(svc, [item])
    return row.model_copy(update={"warnings": warnings})


def _send_etag(row: ItemResponse) -> None:
    send_etag(row.model_dump(mode="json")["updated_at"])


_EXPECTED_HELP = (
    "Pass expected_updated_at (the updated_at you last read) to refuse the change with a 409 "
    "conflict if the item changed since; details.current_updated_at carries the new value."
)


@router.get(
    "/{item_id}",
    expose_as_mcp_tool=True,
    summary="Get item",
    mcp_description=(
        "One item with its project name, tag names, blockers, the items it blocks, "
        "relationships and last change."
    ),
)
async def get_item(
    svc: Agg,
    item_id: str,
) -> ItemDetailResponse:
    """Return an item plus its project name, tag names, and dependency edges."""
    detail = await item_detail(svc, item_id)
    view = detail.view
    relationships = serialize_relationships(detail.relationships, now=svc.local_day.now())
    [row] = await serialize_rows(svc, [view.item])
    _send_etag(row)
    return ItemDetailResponse(
        last_changed=(
            LastChangeResponse.model_validate(detail.last_changed) if detail.last_changed else None
        ),
        item=row,
        project_name=view.project_name,
        tag_names=list(view.tag_names),
        blockers=[str(b) for b in view.blockers],
        blocked_by=[str(b) for b in view.blocked_by],
        relationships=relationships,
    )


@router.get(
    "/{item_id}/history",
    expose_as_mcp_tool=True,
    summary="Item history",
    mcp_description=(
        "An item's change log, newest first: who, when, the field diff and, for an agent's "
        "change, its review (pending, accepted, reverted, dismissed). Shows whether the owner "
        "kept your change."
    ),
)
async def list_item_history(
    agg: Agg,
    item_id: str,
    limit: int = 50,
    cursor: str | None = None,
) -> ItemHistoryResponse:
    """The change log of one item, newest first; changes made between pages are never repeated."""
    size, query = clip_limit(limit), query_fingerprint("list_item_history", item_id)
    before_id = read_after_id(cursor, query)
    found = await agg.item_history(as_item_id(item_id), limit=size + 1, before_id=before_id)
    page = keyset_page(found, size, query, lambda r: int(r["id"]))
    return ItemHistoryResponse(
        item_id=item_id,
        next_cursor=page.next_cursor,
        limit=page.limit,
        items=[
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
            )
            for r in page.window
        ],
    )


@router.post(
    "/import",
    expose_as_mcp_tool=True,
    summary="Import item",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Import one `remote_hits` entry from a text search (a provider item never synced) by "
        "its source and external_id; it becomes a normal item."
    ),
    dependencies=[needs_scope("write")],
)
async def import_item(
    svc: Agg,
    source: Annotated[str, Body(embed=True)],
    external_id: Annotated[str, Body(embed=True)],
) -> ItemResponse:
    """Store a provider item in the cache and return it."""
    require_source(svc, source, enabled=True)
    item_id = await svc.import_remote(source, external_id)
    return (await serialize_rows(svc, [(await svc.get_item(as_item_id(item_id))).item]))[0]


@router.get(
    "/{item_id}/relationships",
    expose_as_mcp_tool=True,
    summary="Item relationships",
    mcp_description=(
        "Why an item may be stuck: parent chain, children with progress, open blockers it "
        "waits on, what it holds up, and root blockers. Answers 'what is holding up X?'."
    ),
)
async def get_item_relationships(
    agg: Agg,
    item_id: str,
) -> RelationshipsResponse:
    """Hierarchy and dependency explanation for one item."""
    return serialize_relationships(
        await agg.item_relationships(as_item_id(item_id)), now=agg.local_day.now()
    )


@router.post(
    "",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Create item",
    mcp_description=(
        "Create a note or task. Without title, the first line of body is used. tags are names, "
        "created if new. priority: urgent, high, medium or low. Pass idempotency_key (any "
        "unique string) so a retry returns the same item instead of a duplicate; reusing a "
        "key with different content is a 409. `warnings` lists [[Title]] links in the body "
        "that matched no item or several."
    ),
)
async def create_item(
    request: Request,
    svc: Agg,
    title: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    is_task: Annotated[Flag, Body(False, embed=True)] = False,
    due: Annotated[str | None, Body(None, embed=True)] = None,
    priority: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Create an item; a repeated ``idempotency_key`` returns the item the first call made."""
    due_at = parse_when(due, day=svc.local_day, field="due") if due else None
    item = await svc.add_item(
        title=title,
        body=body,
        project_id=as_project_id(project_id),
        tags=list(tags or ()),
        is_task=read_flag(is_task, "is_task", False),
        due_at=due_at,
        idempotency_key=request_idempotency_key(request, idempotency_key),
        priority=priority,
    )
    answer_created(item_url(str(item.id)))
    return await _written(svc, item, body)


@router.post(
    "/{item_id}/duplicate",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Duplicate item",
    mcp_description=(
        "Copy an item into a new local item: title plus title_suffix, body, tags, project and "
        "task flag; not done state, due, snooze, dependencies or links. idempotency_key makes "
        "a retry return the first copy."
    ),
)
async def duplicate_item(
    request: Request,
    svc: Agg,
    item_id: str,
    title_suffix: Annotated[str, Body(" (copy)", embed=True)] = " (copy)",
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Clone the given item's editable fields into a new local item."""

    async def copy() -> ItemResponse:
        made = await svc.duplicate_item(as_item_id(item_id), title_suffix=title_suffix)
        [row] = await serialize_rows(svc, [made])
        return row

    row = await create_once(
        svc,
        ItemResponse,
        kind="duplicate",
        key=request_idempotency_key(request, idempotency_key),
        fields={"item_id": item_id, "title_suffix": title_suffix},
        create=copy,
        id_of=lambda r: r.id,
    )
    answer_created(item_url(row.id))
    return row


# HTTP-only: lets the item page flip one Markdown checkbox without resending the body.
@router.post("/{item_id}/body/task", dependencies=[needs_scope("write")])
async def toggle_body_task(
    request: Request,
    svc: Agg,
    item_id: str,
    line: Annotated[int, Body(embed=True)],
    checked: Annotated[Flag, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Set the Markdown task checkbox on a 0-based body line of the note as it was read.

    The version read (``expected_updated_at`` or ``If-Match``) is required: a line number means a
    checkbox only in that version, so a changed note is refused (409, or 412 from ``If-Match``).
    """
    version, from_header = expected_version(request, expected_updated_at)
    expected = parse_expected(version)
    if expected is None:
        raise ValidationError(
            field="expected_updated_at",
            reason="required: the note's updated_at as read, or an If-Match header",
        )
    async with version_checked(from_header):
        saved = await toggle_body_task_line(
            svc, as_item_id(item_id), line, read_flag(checked, "checked"), expected
        )
    [row] = await serialize_rows(svc, [saved])
    _send_etag(row)
    return row


@router.patch(
    "/{item_id}",
    expose_as_mcp_tool=True,
    summary="Update item",
    mcp_description=(
        "Edit an item; pass only the fields to change, and null to clear one (due, project_id, "
        "parent_id, snoozed_until wakes it, priority, plan, repeat, assignee).\n"
        "- priority (urgent/high/medium/low), plan (today/tomorrow/a date; not a deadline), "
        "repeat (daily, weekly, every weekday, every 2 weeks...)\n"
        "- done: true completes, false re-opens; a note or a task with open blockers is "
        "refused unless force=true. Applied first\n"
        "- archived: true archives (hidden from default reads), false restores. Applied "
        "before the other fields\n"
        "- expected_updated_at: the updated_at you read; refused with 409 if it changed since "
        "(over HTTP, If-Match with the item's ETag does the same and answers 412)\n"
        "An invalid pin, priority, plan or repeat changes nothing. `warnings` lists [[Title]] "
        "links in a new body that matched no item or several."
    ),
    dependencies=[needs_scope("write")],
)
async def update_item(
    svc: Agg,
    request: Request,
    item_id: str,
    title: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    is_task: Annotated[Flag, Body(None, embed=True)] = None,
    due: Annotated[str | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
    add_tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove_tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    archived: Annotated[Flag, Body(None, embed=True)] = None,
    done: Annotated[Flag, Body(None, embed=True)] = None,
    force: Annotated[Flag, Body(False, embed=True)] = False,
    snoozed_until: Annotated[str | None, Body(None, embed=True)] = None,
    pinned: Annotated[Flag, Body(None, embed=True)] = None,
    priority: Annotated[str | None, Body(None, embed=True)] = None,
    plan: Annotated[str | None, Body(None, embed=True)] = None,
    plan_evening: Annotated[Flag, Body(False, embed=True)] = False,
    repeat: Annotated[str | None, Body(None, embed=True)] = None,
    assignee: Annotated[str | None, Body(None, embed=True)] = None,
    status: Annotated[str | None, Body(None, embed=True)] = None,
    add_labels: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove_labels: Annotated[list[str] | None, Body(None, embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Edit ``item_id`` in place; only the supplied fields change.

    The one edit route: body, due, project, parent, tags, completion and snooze are all fields
    here. Field changes apply in a fixed order so the returned item reflects every mutation; each
    delegates to the existing service method, so there is no duplicated business logic.
    """
    clear = fields_to_clear(
        await sent_fields(request),
        {
            "title": title,
            "body": body,
            "is_task": is_task,
            "due": due,
            "project_id": project_id,
            "parent_id": parent_id,
            "archived": archived,
            "done": done,
            "snoozed_until": snoozed_until,
            "pinned": pinned,
            "priority": priority,
            "plan": plan,
            "repeat": repeat,
            "assignee": assignee,
            "status": status,
        },
    )
    expected_updated_at, from_header = expected_version(request, expected_updated_at)
    notes: list[str] = []
    async with version_checked(from_header):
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
            clear=clear,
            expected_updated_at=expected_updated_at,
            archived=archived,
            done=done,
            force=read_flag(force, "force", False),
            snoozed_until=snoozed_until,
            pinned=pinned,
            priority=priority,
            plan=plan,
            plan_evening=read_flag(plan_evening, "plan_evening", False),
            repeat=repeat,
            assignee=assignee,
            status=status,
            add_labels=add_labels,
            remove_labels=remove_labels,
            warnings=notes,
        )
    written = await _written(svc, item, body, notes)
    _send_etag(written)
    return written


@ui_router.get("/{item_id}/view")
async def api_item_view(item_id: str, svc: Agg) -> ItemViewResponse:
    """Item, rendered Markdown body, relationships, links and last change in one call."""
    view = await item_view(svc, item_id)
    [shown] = await serialize_rows(svc, [view["item"]])
    relationships = serialize_relationships(view["relationships"], now=svc.local_day.now())
    return ItemViewResponse(
        **{**view, "item": shown, "relationships": relationships, "can": item_can(view["source"])}
    )


@router.post("/authors", dependencies=[needs_scope("read")])
async def api_item_authors(
    svc: Agg,
    ids: Annotated[list[str], Body(embed=True)],
) -> ItemAuthorsResponse:
    """Who created each of up to 200 items (label, and whether an agent key did)."""
    return ItemAuthorsResponse.model_validate({"authors": await item_authors(svc, ids)})


__all__ = ["router", "routers", "ui_router", "ui_routers"]
