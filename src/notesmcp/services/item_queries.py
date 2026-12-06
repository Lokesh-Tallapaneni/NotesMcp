"""The ``find_items`` read model: filtered cursor-paged listing and the lookup modes."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal, cast

from notesmcp.aggregator.provider import RemoteHit
from notesmcp.core.clock import LocalDay
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import TagId, as_item_ids, as_project_id
from notesmcp.core.models import (
    ORDER_BY_COLUMN,
    ORDER_DIRECTION,
    Item,
    ItemQuery,
    Order,
    OrderBy,
    normalize_tag_name,
)
from notesmcp.services.guards import require_source
from notesmcp.services.pagination import clip_limit, clip_offset, decode_cursor, encode_cursor
from notesmcp.services.search import SearchedSource, did_you_mean, searched_sources
from notesmcp.services.tasks import statuses_for
from notesmcp.services.types import WriteService


@dataclass(frozen=True, slots=True)
class ItemPage:
    """One page of items plus how to fetch the next."""

    items: list[Item]
    next_offset: int | None
    next_cursor: str | None
    # Every row the filters match across all pages; None unless asked for (it costs a count).
    total: int | None = None

    @property
    def has_more(self) -> bool:
        """Whether another page exists."""
        return self.next_offset is not None or self.next_cursor is not None


def validate_order(order_by: str, order: str) -> tuple[OrderBy, Order]:
    """Validate wire order params against the allowed literals (422 on bad input)."""
    if order_by not in ORDER_BY_COLUMN:
        raise ValidationError(
            field="order_by",
            reason=f"must be one of {sorted(ORDER_BY_COLUMN)}; got {order_by!r}",
        )
    if order not in ORDER_DIRECTION:
        raise ValidationError(
            field="order", reason=f"must be one of {sorted(ORDER_DIRECTION)}; got {order!r}"
        )
    return cast(OrderBy, order_by), cast(Order, order)


RemoteMode = Literal["auto", "off", "always"]
REMOTE_MODES: tuple[RemoteMode, ...] = ("auto", "off", "always")


def validate_remote(remote: str) -> RemoteMode:
    """Validate the wire `remote` param of a text search (422 on bad input)."""
    if remote not in REMOTE_MODES:
        raise ValidationError(field="remote", reason=f"must be one of {sorted(REMOTE_MODES)}")
    return remote


def sort_value(item: Item, order_by: str) -> str:
    """The stored sort key of ``item`` for the given ordering (empty for a missing due date)."""
    value = {
        "created": item.created_at,
        "updated": item.updated_at,
        "due": item.due_at,
        "title": item.title,
    }[order_by]
    if value is None:
        return ""
    return value if isinstance(value, str) else value.isoformat()


LookupMode = Literal["list", "ids", "external", "text"]

# What each way of reading may be combined with; everything else must be left at its default.
_LOOKUP_ALLOWS: dict[LookupMode, frozenset[str]] = {
    "list": frozenset(),
    "ids": frozenset({"ids", "compact"}),
    "external": frozenset({"source", "external_id", "compact"}),
    "text": frozenset({"text", "source", "limit", "offset", "compact", "remote"}),
}
_DEFAULTS: dict[str, object] = {
    "limit": 100,
    "offset": 0,
    "order_by": "updated",
    "order": "desc",
    "remote": "auto",
}


_TRI_STATE = frozenset({"is_task", "done", "assigned_to_me", "has_due", "archived_only", "pinned"})


def _is_set(name: str, value: object) -> bool:
    """Whether the caller passed ``name`` (a false flag is only 'passed' for a tri-state filter)."""
    if name in _DEFAULTS:
        return value != _DEFAULTS[name]
    if value is None or value == [] or value == "":
        return False
    return value is not False or name in _TRI_STATE


def lookup_mode(params: dict[str, Any]) -> LookupMode:
    """How ``find_items`` reads: a filtered list, by ids, by provider id or by text.

    ``params`` holds every find_items argument by name. Two ways of reading at once, or an
    argument the chosen way does not use, is refused naming both fields.
    """
    chosen = [
        (mode, name)
        for mode, name in (("ids", "ids"), ("external", "external_id"), ("text", "text"))
        if params.get(name) is not None
    ]
    if len(chosen) > 1:
        raise ValidationError(
            field=chosen[1][1], reason=f"cannot be combined with {chosen[0][1]}; pick one"
        )
    mode: LookupMode = cast(LookupMode, chosen[0][0]) if chosen else "list"
    if mode == "external" and params.get("source") is None:
        raise ValidationError(field="source", reason="is required with external_id")
    given = {name for name, value in params.items() if _is_set(name, value)}
    if mode == "list":
        if "remote" in given:
            raise ValidationError(field="remote", reason="only applies together with text")
        return mode
    anchor = chosen[0][1]
    extra = sorted(given - _LOOKUP_ALLOWS[mode])
    if extra:
        raise ValidationError(field=extra[0], reason=f"cannot be combined with {anchor}")
    return mode


async def resolve_tag_ids(
    svc: WriteService,
    tag_ids: list[str] | None,
    tags: list[str] | None,
    *,
    check_ids: bool = True,
) -> frozenset[TagId]:
    """Tag ids to filter on, from ids and names; an unknown name is ``not_found``.

    An unknown id is ``not_found`` too, unless ``check_ids`` is off (bulk_apply matches nothing).
    """
    if not tag_ids and not tags:
        return frozenset()
    if not tags and not check_ids:
        return frozenset(TagId(t) for t in tag_ids or ())
    known = await svc.list_tags()
    by_id = {str(t.id) for t in known}
    by_name = {t.name: str(t.id) for t in known}
    resolved: set[TagId] = set()
    for tid in tag_ids or ():
        if check_ids and tid not in by_id:
            hint = " (that is a tag name; pass it in tags)" if tid in by_name else ""
            raise NotFoundError(f"tag not found: {tid}{hint}")
        resolved.add(TagId(tid))
    for name in tags or ():
        found = by_name.get(name) or by_name.get(normalize_tag_name(name))
        if found is None:
            raise NotFoundError(f"tag not found: {name!r}")
        resolved.add(TagId(found))
    return frozenset(resolved)


def build_item_query(
    day: LocalDay,
    *,
    project_id: str | None = None,
    tag_ids: frozenset[TagId] = frozenset(),
    is_task: bool | None = None,
    done: bool | None = None,
    due_before: str | None = None,
    due_after: str | None = None,
    include_snoozed: bool = False,
    include_archived: bool = False,
    ready_only: bool = False,
    no_project: bool = False,
    assigned_to_me: bool | None = None,
    updated_before: str | None = None,
    created_after: str | None = None,
    done_after: str | None = None,
    has_due: bool | None = None,
    archived_only: bool | None = None,
    pinned: bool | None = None,
    limit: int = 100,
    offset: int = 0,
    order_by: str = "updated",
    order: str = "desc",
) -> ItemQuery:
    """The ``ItemQuery`` for the list filters find_items and bulk_apply share.

    A filter added to find_items is added here, so both read it the same way; dates are read in
    ``day``'s zone and tag names must already be resolved to ids.
    """
    validated_order_by, validated_order = validate_order(order_by, order)

    def when(value: str | None, field: str) -> datetime | None:
        return parse_when(value, day=day, field=field) if value else None

    return ItemQuery(
        project_id=as_project_id(project_id),
        tag_ids=tag_ids,
        is_task=is_task,
        done=done,
        due_before=when(due_before, "due_before"),
        due_after=when(due_after, "due_after"),
        include_snoozed=include_snoozed,
        include_archived=include_archived,
        ready_only=ready_only,
        no_project=no_project,
        assigned_to_me=assigned_to_me,
        updated_before=when(updated_before, "updated_before"),
        created_after=when(created_after, "created_after"),
        done_after=when(done_after, "done_after"),
        has_due=has_due,
        archived_only=bool(archived_only),
        pinned=pinned,
        limit=limit,
        offset=offset,
        order_by=validated_order_by,
        order=validated_order,
    )


async def find_items_page(
    svc: WriteService,
    *,
    project_id: str | None,
    tag_ids: list[str] | None,
    is_task: bool | None,
    done: bool | None,
    due_before: str | None,
    due_after: str | None,
    include_snoozed: bool,
    include_archived: bool,
    ready_only: bool,
    limit: int,
    offset: int,
    order_by: str,
    order: str,
    source: str | None,
    cursor: str | None,
    no_project: bool,
    assigned_to_me: bool | None,
    updated_before: str | None,
    created_after: str | None,
    done_after: str | None,
    has_due: bool | None,
    tags: list[str] | None = None,
    archived_only: bool | None = None,
    with_total: bool = False,
    pinned: bool | None = None,
) -> ItemPage:
    """Validate the filters, run the query and work out the next page."""
    offset = clip_offset(offset)
    limit = clip_limit(limit)
    if project_id and (project := as_project_id(project_id)) is not None:
        await svc.get_project(project)  # an unknown project is not_found, not an empty page
    query = build_item_query(
        svc.local_day,
        project_id=project_id,
        tag_ids=await resolve_tag_ids(svc, tag_ids, tags),
        is_task=is_task,
        done=done,
        due_before=due_before,
        due_after=due_after,
        include_snoozed=include_snoozed,
        include_archived=include_archived,
        ready_only=ready_only,
        no_project=no_project,
        assigned_to_me=assigned_to_me,
        updated_before=updated_before,
        created_after=created_after,
        done_after=done_after,
        has_due=has_due,
        archived_only=archived_only,
        pinned=pinned,
        order_by=order_by,
        order=order,
    )
    validated_order_by, validated_order = query.order_by, query.order
    after = decode_cursor(cursor, validated_order_by, validated_order) if cursor else None
    # One extra row tells us whether another page exists.
    query = replace(query, limit=limit + 1, offset=0 if after else offset, after=after)
    fetched = await svc.find_items(query, source=source)
    has_more = len(fetched) > limit
    items = fetched[:limit]
    next_cursor = (
        encode_cursor(
            validated_order_by,
            validated_order,
            sort_value(items[-1], validated_order_by),
            str(items[-1].id),
        )
        if has_more
        else None
    )
    total = None
    if with_total:
        counted = replace(query, after=None, offset=0)
        total = await svc.cache.count_item_rows(source=source, **counted.row_filters())
    return ItemPage(
        items=items,
        # Paging by cursor ignores offset, so an offset built from it would point at the wrong row.
        next_offset=(offset + len(items)) if has_more and after is None else None,
        next_cursor=next_cursor,
        total=total,
    )


MAX_BATCH_IDS = 100

# find_items arguments that pick a way of reading or shape rows, not list filters.
_NOT_LIST_FILTERS = frozenset({"compact", "with_status", "ids", "external_id", "text", "remote"})


@dataclass(frozen=True, slots=True)
class ItemRows:
    """What ``find_items`` returns for every way of reading; search facts only for text."""

    items: list[Item]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None
    next_cursor: str | None = None
    statuses: dict[str, dict[str, Any]] | None = None
    snippets: dict[str, str] | None = None
    searched_sources: list[SearchedSource] | None = None
    remote_hits: list[RemoteHit] | None = None
    remote_status: dict[str, str] | None = None
    did_you_mean: str | None = None
    did_you_mean_count: int | None = None


async def read_items(svc: WriteService, params: dict[str, Any]) -> ItemRows:
    """Run ``find_items``: a filtered list, or a read by ids, by provider id or by text.

    ``params`` holds every find_items argument by name.
    """
    validate_remote(params["remote"])
    mode = lookup_mode(params)
    if mode == "ids":
        return await _read_by_ids(svc, params["ids"])
    if mode == "external":
        return await _read_by_external(svc, params["source"], params["external_id"])
    require_source(svc, params["source"])
    if mode == "text":
        return await _search(
            svc,
            text=params["text"],
            limit=params["limit"],
            offset=params["offset"],
            source=params["source"],
            remote=params["remote"],
        )
    filters = {k: v for k, v in params.items() if k not in _NOT_LIST_FILTERS}
    page = await find_items_page(svc, **filters)
    statuses = None
    if params["with_status"]:
        statuses = await statuses_for(svc, [str(i.id) for i in page.items if i.is_task])
    return ItemRows(
        items=page.items,
        truncated=page.has_more,
        next_offset=page.next_offset,
        next_cursor=page.next_cursor,
        total=page.total,
        statuses=statuses,
    )


async def _read_by_ids(svc: WriteService, ids: list[str]) -> ItemRows:
    """Items in the order given; unknown ids are skipped."""
    if len(ids) > MAX_BATCH_IDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_BATCH_IDS} ids per call")
    items = await svc.items_by_ids([str(i) for i in as_item_ids(ids)])
    return ItemRows(items=items, truncated=False, total=len(items))


async def _read_by_external(svc: WriteService, source: str, external_id: str) -> ItemRows:
    """The local item for a ``(source, external_id)`` pair; no items when it is not synced."""
    require_source(svc, source, enabled=True)
    item = await svc.find_item_by_external(source, external_id)
    items = [] if item is None else [item]
    return ItemRows(items=items, truncated=False, total=len(items))


async def _search(
    svc: WriteService,
    *,
    text: str,
    limit: int,
    offset: int,
    source: str | None,
    remote: str,
) -> ItemRows:
    """Full-text search across item title and body, with highlighted snippets."""
    limit = clip_limit(limit)
    offset = clip_offset(offset)
    # Page in SQL (LIMIT/OFFSET); overfetch by one row to detect another page without a count.
    hits = await svc.search_with_snippets(text, limit=limit + 1, offset=offset, source=source)
    window = hits[:limit]
    truncated = len(hits) > limit
    remote_hits: list[RemoteHit] = []
    remote_status: dict[str, str] = {}
    if (
        remote != "off"
        and offset == 0
        and (remote == "always" or not window)
        and svc.has_remote_search()
    ):
        found = await svc.remote_search(
            text, limit=min(limit, 10), only=[source] if source else None
        )
        remote_hits = list(found.hits)
        remote_status = found.sources
    suggestion, suggestion_count = (
        await did_you_mean(svc, text, source) if not window and offset == 0 else (None, None)
    )
    return ItemRows(
        items=[h.item for h in window],
        truncated=truncated,
        next_offset=(offset + len(window)) if truncated else None,
        snippets={str(h.item.id): h.snippet for h in window},
        searched_sources=await searched_sources(svc, source),
        remote_hits=remote_hits,
        remote_status=remote_status,
        did_you_mean=suggestion,
        did_you_mean_count=suggestion_count,
    )
