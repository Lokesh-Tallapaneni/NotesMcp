"""Items API: read, history, create, edit and duplicate items (most routes are also MCP tools)."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Literal

from veloce import APIRouter, Body, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id, as_project_id
from notesmcp.core.models import Item, PriorityLevel, optional_text, require_text
from notesmcp.core.paths import item_url
from notesmcp.core.sections import BodyAction, outline, read_sections
from notesmcp.services.catalog import item_can
from notesmcp.services.guards import require_source
from notesmcp.services.item_queries import read_item_by_external, read_items_by_ids
from notesmcp.services.item_updates import edit_body as edit_body_part
from notesmcp.services.item_updates import (
    fields_to_clear,
    parse_expected,
    update_item_fields,
)
from notesmcp.services.item_updates import toggle_body_task as toggle_body_task_line
from notesmcp.services.items import item_detail, item_links, item_view, source_files
from notesmcp.web.api._responses import (
    answer_created,
    create_once,
    expected_version,
    request_idempotency_key,
    send_etag,
    sent_fields,
    version_checked,
)
from notesmcp.web.deps import Agg, Flag, RequiredFlag, needs_scope, read_flag
from notesmcp.web.schemas import (
    ItemDetailResponse,
    ItemLinksResponse,
    ItemReadResponse,
    ItemResponse,
    ItemViewResponse,
    LastChangeResponse,
    SectionResponse,
    SourceFileResponse,
)
from notesmcp.web.serialization import serialize_relationships, serialize_rows

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/items", tags=["items"])
ui_router = APIRouter(prefix="/items", tags=["items"])
routers = (router,)
ui_routers = (ui_router,)


async def _written(
    svc: AggregatorService,
    item: Item,
    body: str | None,
    notes: list[str] | None = None,
    *,
    preview: bool,
    titled: bool = False,
) -> ItemResponse:
    """The written item, with what to know of the ``[[Title]]`` links in ``body`` and, when the
    write set its title, of the links that stay on an item that had it before."""
    key = str(item.id)
    warnings = await svc.wikilink_warnings(key, body) if body else []
    if titled:
        warnings += await svc.title_warnings(key, item.title)
    warnings += notes or []
    # An agent just sent the body, so its answer carries only a preview (body_truncated).
    [row] = await serialize_rows(svc, [item], compact=preview)
    return row.model_copy(update={"warnings": warnings})


def _send_etag(row: ItemResponse) -> None:
    send_etag(row.model_dump(mode="json")["updated_at"])


_EXPECTED_HELP = (
    "Pass expected_updated_at (the updated_at you last read) to refuse the change with a 409 "
    "conflict if the item changed since; details.current_updated_at carries the new value."
)


@router.get(
    "",
    expose_as_mcp_tool=True,
    summary="Get item",
    mcp_description=(
        "One item (item_id, or source + external_id: a provider's own id, such as "
        "'acme/web#501') with its project name, tag names, last change and relationships: "
        "parent chain, children with progress, waits_on (open blockers it waits for), holds_up "
        "(items waiting for it) and root blockers. Answers 'what is holding up X?'. links: up "
        "to 20 each way and the [[Title]] links that open nothing yet. For a long note, "
        "view=outline answers its headings and no body; then section=[heading, ...] answers "
        "only those parts (body_truncated=true: never send that body back whole, use "
        "edit_body).\n"
        "Or ids: up to 100 items as rows in `items`, in order; unknown ids are skipped; "
        "compact=false for full bodies."
    ),
)
async def get_item(
    svc: Agg,
    item_id: str | None = None,
    view: Literal["full", "outline"] = "full",
    section: list[str] | None = None,
    source: str | None = None,
    external_id: str | None = None,
    ids: list[str] | None = None,
    compact: bool = True,
) -> ItemReadResponse:
    """One item in full by its id or its provider's id, or rows for up to 100 ids."""
    given = {"item_id": item_id, "external_id": external_id, "ids": ids}
    asked = [name for name, value in given.items() if value is not None]
    if len(asked) != 1:
        raise ValidationError(
            field=asked[1] if asked else "item_id",
            reason=f"give one of item_id, external_id (with source) and ids; got {asked or 'none'}",
        )
    if (source is None) != (external_id is None):
        raise ValidationError(field="source", reason="goes with external_id, both or neither")
    if ids is not None:
        if view != "full" or section:
            raise ValidationError(field="ids", reason="cannot be combined with view or section")
        return ItemReadResponse(
            items=await serialize_rows(svc, await read_items_by_ids(svc, ids), compact)
        )
    if source is not None and external_id is not None:
        item_id = str((await read_item_by_external(svc, source, external_id)).id)
    found = await _detail(svc, str(item_id), view, section)
    return ItemReadResponse(**{name: getattr(found, name) for name in found.model_fields_set})


# HTTP-only: get_item is the tool.
@router.get("/{item_id}")
async def read_item(
    svc: Agg,
    item_id: str,
    view: Literal["full", "outline"] = "full",
    section: list[str] | None = None,
) -> ItemDetailResponse:
    """Return an item plus its project name, tag names, relationships, links and last change."""
    return await _detail(svc, item_id, view, section)


async def _detail(
    svc: AggregatorService, item_id: str, view: str, section: list[str] | None
) -> ItemDetailResponse:
    if view == "outline" and section:
        raise ValidationError(field="section", reason="not with view=outline; ask one or the other")
    detail = await item_detail(svc, item_id)
    found = detail.view
    relationships = serialize_relationships(detail.relationships, now=svc.local_day.now())
    [row] = await serialize_rows(svc, [found.item])
    _send_etag(row)
    sections: list[SectionResponse] | None = None
    if view == "outline":
        parts = await asyncio.to_thread(outline, found.item.body)
        sections = [SectionResponse.model_validate(part.wire()) for part in parts]
        row = row.model_copy(update={"body": "", "body_truncated": bool(found.item.body)})
    elif section:
        text = await asyncio.to_thread(read_sections, found.item.body, section)
        row = row.model_copy(update={"body": text, "body_truncated": True})
    return ItemDetailResponse(
        last_changed=(
            LastChangeResponse.model_validate(detail.last_changed) if detail.last_changed else None
        ),
        item=row,
        project_name=found.project_name,
        tag_names=list(found.tag_names),
        relationships=relationships,
        links=ItemLinksResponse.model_validate(await item_links(svc, found.item)),
        remote_attachments=[
            SourceFileResponse(name=file["name"], size=file["size"], href=file["href"])
            for file in await source_files(svc, str(found.item.id))
        ]
        or None,
        outline=sections,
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
    """Store a provider item in the cache and return it: 201 when new, 200 when already stored."""
    require_source(svc, source, enabled=True)
    stored = await svc.find_item_by_external(source, external_id)
    item_id = await svc.import_remote(source, external_id)
    if stored is None:
        answer_created(item_url(item_id))
    return (await serialize_rows(svc, [(await svc.get_item(as_item_id(item_id))).item]))[0]


@router.post(
    "",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Create item",
    mcp_description=(
        "Create a note or task. Without title, the first line of body is used. tags are names, "
        "created if new. due, priority and repeat (daily, every 2 weeks...) go in the same "
        "call; due or repeat makes it a task. Pass idempotency_key (any "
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
    is_task: Annotated[Flag, Body(None, embed=True)] = None,
    due: Annotated[str | None, Body(None, embed=True, description="ISO 8601 or words")] = None,
    priority: Annotated[
        PriorityLevel | None, Body(None, embed=True, description="urgent, high, medium or low")
    ] = None,
    repeat: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Create an item; a repeated ``idempotency_key`` returns the item the first call made."""
    due_at = parse_when(due, day=svc.local_day, field="due") if due else None
    item = await svc.add_item(
        title=title,
        body=body,
        project_id=as_project_id(project_id),
        tags=list(tags or ()),
        is_task=is_task,
        due_at=due_at,
        idempotency_key=request_idempotency_key(request, idempotency_key),
        priority=priority,
        repeat=repeat,
    )
    answer_created(item_url(str(item.id)))
    return await _written(svc, item, body, preview=request.is_mcp, titled=True)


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
        # An agent can read the copy's body, so its answer carries only a preview.
        [row] = await serialize_rows(svc, [made], compact=request.is_mcp)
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


@router.post(
    "/{item_id}/body/edit",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Edit body",
    mcp_description=(
        "Change one part of a local item's body without resending it. action: append or prepend "
        "text, replace (the text under section, or the whole body), find_replace (find becomes "
        "text; it must stand once, or replace_all=true). section limits any of them to one "
        "heading and the smaller headings under it; the heading itself stays. "
        "expected_updated_at is required, the updated_at you read: a 409 means the note changed, "
        "and its details hold current_section and current_updated_at to retry with. Answers the "
        "changed section as body."
    ),
)
async def edit_body(
    request: Request,
    svc: Agg,
    item_id: str,
    action: Annotated[BodyAction, Body(embed=True)],
    text: Annotated[str, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
    section: Annotated[
        str | None, Body(None, embed=True, description="a heading's words, without the #")
    ] = None,
    find: Annotated[
        str | None, Body(None, embed=True, description="the exact text to replace")
    ] = None,
    replace_all: Annotated[Flag, Body(False, embed=True)] = False,
) -> ItemResponse:
    """Append to, prepend to or replace a part of a local item's body, in the version read."""
    version, from_header = expected_version(request, expected_updated_at)
    expected = parse_expected(version)
    if expected is None:
        raise ValidationError(
            field="expected_updated_at",
            reason="required: the note's updated_at as read, or an If-Match header",
        )
    async with version_checked(from_header):
        edit = await edit_body_part(
            svc,
            as_item_id(item_id),
            action,
            require_text(text, "text"),
            expected=expected,
            section=optional_text(section, "section"),
            find=optional_text(find, "find"),
            replace_all=read_flag(replace_all, "replace_all", False),
        )
    row = await _written(svc, edit.item, text, preview=True)
    _send_etag(row)
    cut = edit.changed != edit.item.body
    return row.model_copy(update={"body": edit.changed, "body_truncated": cut})


# HTTP-only: lets the item page flip one Markdown checkbox without resending the body.
@router.post("/{item_id}/body/task", dependencies=[needs_scope("write")])
async def toggle_body_task(
    request: Request,
    svc: Agg,
    item_id: str,
    line: Annotated[int, Body(embed=True)],
    checked: Annotated[RequiredFlag, Body(embed=True)],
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
        saved = await toggle_body_task_line(svc, as_item_id(item_id), line, checked, expected)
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
        "- priority, plan (today/tomorrow/a date; not a deadline), "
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
    is_task: Annotated[Flag, Body(None, embed=True, description="true makes a note a task")] = None,
    due: Annotated[
        str | None, Body(None, embed=True, description="the deadline: ISO 8601 or words")
    ] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    parent_id: Annotated[
        str | None, Body(None, embed=True, description="the item this is a subtask of")
    ] = None,
    add_tags: Annotated[
        list[str] | None, Body(None, embed=True, description="tag names, created if new")
    ] = None,
    remove_tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    archived: Annotated[Flag, Body(None, embed=True)] = None,
    done: Annotated[Flag, Body(None, embed=True)] = None,
    force: Annotated[Flag, Body(False, embed=True)] = False,
    snoozed_until: Annotated[str | None, Body(None, embed=True)] = None,
    pinned: Annotated[Flag, Body(None, embed=True)] = None,
    priority: Annotated[PriorityLevel | None, Body(None, embed=True)] = None,
    plan: Annotated[
        str | None,
        Body(None, embed=True, description="the day to work on it, not its deadline (due)"),
    ] = None,
    plan_evening: Annotated[Flag, Body(False, embed=True)] = False,
    repeat: Annotated[str | None, Body(None, embed=True)] = None,
    assignee: Annotated[
        str | None, Body(None, embed=True, description="a person's id from list_project_people")
    ] = None,
    status: Annotated[
        str | None,
        Body(None, embed=True, description="the provider's own state, synced items only"),
    ] = None,
    add_labels: Annotated[
        list[str] | None, Body(None, embed=True, description="provider labels, synced items only")
    ] = None,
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
    written = await _written(
        svc, item, body, notes, preview=request.is_mcp, titled=title is not None
    )
    _send_etag(written)
    return written


@ui_router.get("/{item_id}/view")
async def api_item_view(item_id: str, svc: Agg) -> ItemViewResponse:
    """Item, rendered Markdown body, relationships, links and last change in one call."""
    view = await item_view(svc, item_id)
    [shown] = await serialize_rows(svc, [view["item"]])
    relationships = serialize_relationships(view["relationships"], now=svc.local_day.now())
    can = item_can(view["source"])
    shaped = {**view, "item": shown, "relationships": relationships, "can": can}
    return ItemViewResponse.model_validate(shaped)


__all__ = ["router", "routers", "ui_router", "ui_routers"]
