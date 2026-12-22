"""The ``find_items`` read model (filtered cursor-paged listing and the lookups by id) and the
``search_items`` text search."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal, cast

from notesmcp.aggregator import AggregatorService
from notesmcp.core.clock import LocalDay
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import TagId, as_item_ids, as_project_id
from notesmcp.core.models import (
    ORDER_BY_COLUMN,
    ORDER_DIRECTION,
    SEARCH_SORTS,
    Item,
    ItemQuery,
    Order,
    OrderBy,
    SearchSort,
    normalize_tag_name,
)
from notesmcp.providers.contract import RemoteHit
from notesmcp.services.guards import require_source
from notesmcp.services.pagination import (
    clip_limit,
    item_cursor,
    offset_cursor,
    query_fingerprint,
    read_item_cursor,
    read_offset_cursor,
)
from notesmcp.services.search import (
    SearchedSource,
    did_you_mean,
    hidden_matches,
    searched_sources,
)
from notesmcp.services.tasks import statuses_for


@dataclass(frozen=True, slots=True)
class ItemPage:
    """One page of items plus how to fetch the next."""

    items: list[Item]
    next_cursor: str | None
    limit: int
    # Every row the filters match across all pages; None unless asked for (it costs a count).
    total: int | None = None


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


def _sort_point(value: str, order_by: str) -> tuple[int, float | str]:
    """A sort key as SQL orders it: no due date first (``COALESCE(instant, 0)``), times by
    instant, titles as text. A value that is not a time (a forged cursor) is refused."""
    if order_by == "title":
        return 1, value
    if not value:
        return 0, 0.0
    try:
        return 1, datetime.fromisoformat(value).timestamp()
    except ValueError as exc:
        raise ValidationError(field="cursor", reason="not a valid cursor") from exc


def item_sort_key(item: Item, order_by: str) -> tuple[tuple[int, float | str], str]:
    """``(sort point, id)``: the total order a keyset cursor pages items in."""
    return _sort_point(sort_value(item, order_by), order_by), str(item.id)


def rows_after(
    items: Sequence[Item], after: tuple[str, str] | None, order_by: str, order: str
) -> list[Item]:
    """``items`` sorted by ``order_by``/``order``, from just after the keyset ``after``."""
    ordered = sorted(items, key=lambda i: item_sort_key(i, order_by), reverse=order == "desc")
    if after is None:
        return ordered
    mark = (_sort_point(after[0], order_by), after[1])
    if order == "asc":
        return [i for i in ordered if item_sort_key(i, order_by) > mark]
    return [i for i in ordered if item_sort_key(i, order_by) < mark]


LookupMode = Literal["list", "ids", "external"]

# What each way of reading may be combined with; everything else must be left at its default.
_LOOKUP_ALLOWS: dict[LookupMode, frozenset[str]] = {
    "list": frozenset(),
    "ids": frozenset({"ids", "compact", "with_status", "with_made_by"}),
    "external": frozenset({"source", "external_id", "compact"}),
}
_DEFAULTS: dict[str, object] = {"limit": 100, "order_by": "updated", "order": "desc"}


_TRI_STATE = frozenset({"is_task", "done", "assigned_to_me", "has_due", "archived_only", "pinned"})


def _is_set(name: str, value: object) -> bool:
    """Whether the caller passed ``name`` (a false flag is only 'passed' for a tri-state filter)."""
    if name in _DEFAULTS:
        return value != _DEFAULTS[name]
    if value is None or value == [] or value == "":
        return False
    return value is not False or name in _TRI_STATE


def lookup_mode(params: dict[str, Any]) -> LookupMode:
    """How ``find_items`` reads: a filtered list, by ids or by provider id.

    ``params`` holds every find_items argument by name. Two ways of reading at once, or an
    argument the chosen way does not use, is refused naming both fields.
    """
    chosen = [
        (mode, name)
        for mode, name in (("ids", "ids"), ("external", "external_id"))
        if params.get(name) is not None
    ]
    if len(chosen) > 1:
        raise ValidationError(
            field=chosen[1][1], reason=f"cannot be combined with {chosen[0][1]}; pick one"
        )
    mode: LookupMode = cast(LookupMode, chosen[0][0]) if chosen else "list"
    if mode == "external" and params.get("source") is None:
        raise ValidationError(field="source", reason="is required with external_id")
    if mode == "list":
        return mode
    given = {name for name, value in params.items() if _is_set(name, value)}
    anchor = chosen[0][1]
    extra = sorted(given - _LOOKUP_ALLOWS[mode])
    if extra:
        raise ValidationError(field=extra[0], reason=f"cannot be combined with {anchor}")
    return mode


async def resolve_tag_ids(
    svc: AggregatorService,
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
        order_by=validated_order_by,
        order=validated_order,
    )


# Arguments that do not change which rows a list holds or their order.
_NOT_IN_FINGERPRINT = frozenset({"svc", "limit", "cursor", "with_total"})


async def find_items_page(
    svc: AggregatorService,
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
    """Validate the filters, run the query and work out the next page (a keyset cursor).

    The cursor is bound to the filters as sent (not as parsed, so ``due_before=now`` still pages)
    and to the ordering, so reusing it with other filters is a 422.
    """
    sent = {k: v for k, v in locals().items() if k not in _NOT_IN_FINGERPRINT}
    fingerprint = query_fingerprint("find_items", sent)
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
    after = read_item_cursor(cursor, fingerprint)
    # One extra row tells us whether another page exists.
    query = replace(query, limit=limit + 1, offset=0, after=after)
    fetched = await svc.find_items(query, source=source)
    items = fetched[:limit]
    next_cursor = (
        item_cursor(sort_value(items[-1], query.order_by), str(items[-1].id), fingerprint)
        if len(fetched) > limit
        else None
    )
    total = None
    if with_total:
        counted = replace(query, after=None, offset=0)
        total = await svc.cache.count_item_rows(source=source, **counted.row_filters())
    return ItemPage(items=items, next_cursor=next_cursor, limit=limit, total=total)


MAX_BATCH_IDS = 100

# find_items arguments that pick a way of reading or shape rows, not list filters.
_NOT_LIST_FILTERS = frozenset({"compact", "with_status", "with_made_by", "ids", "external_id"})


@dataclass(frozen=True, slots=True)
class ItemRows:
    """What ``find_items`` and ``search_items`` return; the search facts only for a search."""

    items: list[Item]
    limit: int
    next_cursor: str | None = None
    total: int | None = None
    statuses: dict[str, dict[str, Any]] | None = None
    made_by: dict[str, str] | None = None
    snippets: dict[str, str] | None = None
    searched_sources: list[SearchedSource] | None = None
    remote_hits: list[RemoteHit] | None = None
    remote_status: dict[str, str] | None = None
    did_you_mean: str | None = None
    did_you_mean_count: int | None = None
    hidden_matches: int | None = None


async def read_items(svc: AggregatorService, params: dict[str, Any]) -> ItemRows:
    """Run ``find_items``: a filtered list, or a read by ids or by provider id.

    ``params`` holds every find_items argument by name.
    """
    mode = lookup_mode(params)
    if mode == "ids":
        rows = await _read_by_ids(svc, params["ids"])
    elif mode == "external":
        return await _read_by_external(svc, params["source"], params["external_id"])
    else:
        require_source(svc, params["source"])
        filters = {k: v for k, v in params.items() if k not in _NOT_LIST_FILTERS}
        page = await find_items_page(svc, **filters)
        rows = ItemRows(
            items=page.items, limit=page.limit, next_cursor=page.next_cursor, total=page.total
        )
    return await _with_row_facts(
        svc, rows, status=params["with_status"], made_by=params["with_made_by"]
    )


async def _with_row_facts(
    svc: AggregatorService, rows: ItemRows, *, status: bool, made_by: bool
) -> ItemRows:
    """Add each task's status and the agent behind each agent-made item, read once per page."""
    statuses = (
        await statuses_for(svc, [str(i.id) for i in rows.items if i.is_task]) if status else None
    )
    agents = await _agent_creators(svc, rows.items) if made_by else None
    return replace(rows, statuses=statuses, made_by=agents)


async def _agent_creators(svc: AggregatorService, items: list[Item]) -> dict[str, str]:
    """Item id to the agent's label, for each item an agent key created."""
    creators = await svc.cache.get_creators_by_ids([str(i.id) for i in items])
    return {item_id: c["actor"] for item_id, c in creators.items() if c["is_agent"]}


async def _read_by_ids(svc: AggregatorService, ids: list[str]) -> ItemRows:
    """Items in the order given; unknown ids are skipped."""
    if len(ids) > MAX_BATCH_IDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_BATCH_IDS} ids per call")
    items = await svc.items_by_ids([str(i) for i in as_item_ids(ids)])
    return ItemRows(items=items, limit=MAX_BATCH_IDS, total=len(items))


async def _read_by_external(svc: AggregatorService, source: str, external_id: str) -> ItemRows:
    """The local item for a ``(source, external_id)`` pair; no items when it is not synced."""
    require_source(svc, source, enabled=True)
    item = await svc.find_item_by_external(source, external_id)
    items = [] if item is None else [item]
    return ItemRows(items=items, limit=1, total=len(items))


async def search_items(
    svc: AggregatorService,
    *,
    text: str,
    limit: int,
    cursor: str | None,
    source: str | None,
    remote: str,
    sort: SearchSort = "best",
) -> ItemRows:
    """Full-text search across item title and body, with highlighted snippets.

    Hits come in ``sort`` order (rank by default), so the cursor is an offset bound to the
    words, source and sort searched."""
    validate_remote(remote)
    if sort not in SEARCH_SORTS:
        raise ValidationError(
            field="sort", reason=f"must be one of {list(SEARCH_SORTS)}; got {sort!r}"
        )
    require_source(svc, source)
    limit = clip_limit(limit)
    query = query_fingerprint("search", text, source, sort)
    offset = read_offset_cursor(cursor, query)
    # Page in SQL (LIMIT/OFFSET); overfetch by one row to detect another page without a count.
    hits = await svc.search_with_snippets(
        text, limit=limit + 1, offset=offset, source=source, sort=sort
    )
    window = hits[:limit]
    next_cursor = offset_cursor(offset + len(window), query) if len(hits) > limit else None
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
        limit=limit,
        next_cursor=next_cursor,
        snippets={str(h.item.id): h.snippet for h in window},
        searched_sources=await searched_sources(svc, source),
        remote_hits=remote_hits,
        remote_status=remote_status,
        did_you_mean=suggestion,
        did_you_mean_count=suggestion_count,
        hidden_matches=(
            await hidden_matches(svc, text, source) if not window and offset == 0 else None
        ),
    )
