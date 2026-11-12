"""Read-side query operations."""

from __future__ import annotations

import difflib
import re
from dataclasses import asdict
from typing import Annotated, cast

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import parse_when, require_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import TagId, as_item_id, as_project_id
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, Item, ItemQuery, Order, OrderBy
from notesmcp.operations.serialization import (
    serialize_agent_context,
    serialize_item,
    serialize_items_page,
)
from notesmcp.web.deps import WriteService, get_aggregator, get_service
from notesmcp.web.guards import require_aggregator
from notesmcp.web.pagination import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    clip_limit,
    clip_offset,
    decode_cursor,
    encode_cursor,
    paged_window,
)
from notesmcp.web.schemas import (
    ActivityEventResponse,
    AgentContextResponse,
    BackendInfoResponse,
    ItemLookupResponse,
    ItemResponse,
    ItemsListResponse,
    ItemWithSnippetResponse,
    RecentActivityResponse,
    RemoteHitResponse,
    ReviewResponse,
    SearchedSourceResponse,
    SearchResponse,
    StatsResponse,
    SummaryResponse,
    SummaryRowResponse,
    TodayResponse,
)

router = APIRouter(tags=["queries"])

MAX_BATCH_IDS = 100


def _validate_order(order_by: str, order: str) -> tuple[OrderBy, Order]:
    """Validate wire order params against the allowed literals (422 on bad input)."""
    if order_by not in ORDER_BY_COLUMN:
        raise ValidationError(field="order_by", reason=f"must be one of {sorted(ORDER_BY_COLUMN)}")
    if order not in ORDER_DIRECTION:
        raise ValidationError(field="order", reason=f"must be one of {sorted(ORDER_DIRECTION)}")
    return cast(OrderBy, order_by), cast(Order, order)


# Read ops register on both GET (canonical) and POST (deprecation-window alias).
# The MCP tool tag rides ONLY the first decorator (GET) so Veloce doesn't
# collide on the tool name; POST is HTTP-only.


@router.get(
    "/api/today",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Daily triage view. Returns four buckets: overdue, due_today, "
        "snoozed_waking_today, recently_done (last 24h). Each bucket is capped "
        "at 500 rows; the per-bucket `truncated` flags say when the cap hit. "
        "`totals` reports the pre-cap size of each bucket so the caller can "
        "render 'showing 500 of N'. If any bucket is truncated, use find_items "
        "with the equivalent filter and paginate via offset to see the rest."
    ),
)
@router.post("/api/today")
async def today(svc: Annotated[WriteService, Depends(get_service)]) -> TodayResponse:
    """Return today's overdue / due / waking / recently-done buckets."""
    buckets = await svc.today()
    cap = MAX_LIMIT
    return TodayResponse(
        overdue=[serialize_item(i) for i in buckets.overdue[:cap]],
        due_today=[serialize_item(i) for i in buckets.due_today[:cap]],
        snoozed_waking_today=[serialize_item(i) for i in buckets.snoozed_waking_today[:cap]],
        recently_done=[serialize_item(i) for i in buckets.recently_done[:cap]],
        truncated={
            "overdue": len(buckets.overdue) > cap,
            "due_today": len(buckets.due_today) > cap,
            "snoozed_waking_today": len(buckets.snoozed_waking_today) > cap,
            "recently_done": len(buckets.recently_done) > cap,
        },
        totals={
            "overdue": len(buckets.overdue),
            "due_today": len(buckets.due_today),
            "snoozed_waking_today": len(buckets.snoozed_waking_today),
            "recently_done": len(buckets.recently_done),
        },
    )


# HTTP-only (agents use find_items instead — this is a UI convenience endpoint).
@router.get("/api/inbox")
@router.post("/api/inbox")
async def inbox(
    svc: Annotated[WriteService, Depends(get_service)],
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> ItemsListResponse:
    """Return items with no project assignment."""
    limit = clip_limit(limit)
    offset = clip_offset(offset)
    items = await svc.inbox()
    return serialize_items_page(items, offset=offset, limit=limit)


@router.get(
    "/api/review",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Weekly review buckets since a date. Returns created, completed, "
        "still_open, stale — each capped at 500. Per-bucket `truncated` flags "
        "indicate when the cap hit. `totals` reports the pre-cap size of each "
        "bucket. If any bucket is truncated, use find_items with the equivalent "
        "filter and paginate via offset to see the rest."
    ),
)
@router.post("/api/review")
async def review(
    svc: Annotated[WriteService, Depends(get_service)],
    since: str,
) -> ReviewResponse:
    """Return the review buckets since the given timestamp."""
    when = require_when("since", since)
    b = await svc.review(since=when)
    cap = MAX_LIMIT
    return ReviewResponse(
        created=[serialize_item(i) for i in b.created[:cap]],
        completed=[serialize_item(i) for i in b.completed[:cap]],
        still_open=[serialize_item(i) for i in b.still_open[:cap]],
        stale=[serialize_item(i) for i in b.stale[:cap]],
        truncated={
            "created": len(b.created) > cap,
            "completed": len(b.completed) > cap,
            "still_open": len(b.still_open) > cap,
            "stale": len(b.stale) > cap,
        },
        totals={
            "created": len(b.created),
            "completed": len(b.completed),
            "still_open": len(b.still_open),
            "stale": len(b.stale),
        },
    )


# HTTP-only.
@router.get("/api/ready-to-work")
@router.post("/api/ready-to-work")
async def ready_to_work(
    svc: Annotated[WriteService, Depends(get_service)],
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> ItemsListResponse:
    """Return open tasks whose blockers are all done."""
    limit = clip_limit(limit)
    offset = clip_offset(offset)
    items = await svc.ready_to_work()
    return serialize_items_page(items, offset=offset, limit=limit)


# HTTP-only.
@router.get("/api/stale-tasks")
@router.post("/api/stale-tasks")
async def stale_tasks(
    svc: Annotated[WriteService, Depends(get_service)],
    min_age_days: int = 14,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> ItemsListResponse:
    """Return open tasks idle for at least ``min_age_days``."""
    limit = clip_limit(limit)
    offset = clip_offset(offset)
    items = await svc.stale_open_tasks(min_age_days=min_age_days)
    return serialize_items_page(items, offset=offset, limit=limit)


@router.get(
    "/api/recent-activity",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Workspace-wide change feed, newest first: kind, item id, title and time. "
        "Paginate with limit/offset."
    ),
)
@router.post("/api/recent-activity")
async def recent_activity(
    svc: Annotated[WriteService, Depends(get_service)],
    limit: int = 10,
    offset: int = 0,
) -> RecentActivityResponse:
    """Return the last ``limit`` item events newest-first."""
    limit = clip_limit(limit)
    offset = clip_offset(offset)
    events = await svc.recent_activity(limit=offset + limit + 1)
    page = paged_window(events, offset, limit)
    window = page.window
    latest = (
        await svc.cache.latest_changes([str(e.item_id) for e in window])
        if isinstance(svc, AggregatorService)
        else {}
    )
    return RecentActivityResponse(
        events=[
            ActivityEventResponse(
                kind=e.kind,
                item_id=str(e.item_id),
                title=e.title,
                occurred_at=e.occurred_at.isoformat(),
                actor=str(latest[str(e.item_id)]["actor_label"])
                if str(e.item_id) in latest
                else None,
            )
            for e in window
        ],
        truncated=page.truncated,
        next_offset=page.next_offset,
    )


@router.get(
    "/api/find-items",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Filter items by project, tags, task/done flags, due window, etc. "
        "Returns {items, has_more, next_cursor}. Use this for any list-style "
        "read. Defaults hide archived items and snoozed items. If has_more=true, "
        "call again with the same filters and cursor=next_cursor to get the next "
        "page; the cursor stays correct while other sessions add or edit items "
        "(each item is returned exactly once). Extra filters: no_project=true (the inbox), "
        "assigned_to_me, updated_before (stale work), created_after, done_after, "
        "has_due=false (undated). Pass compact=true to get a short body preview "
        "(body_truncated=true when cut) instead of the full note text — much smaller for "
        "long lists; fetch the full item with get_item. Keep order_by/order identical "
        "between calls. Loop until has_more=false. offset still works but can "
        "skip or repeat rows when the data changes between pages."
    ),
)
@router.post("/api/find-items")
async def find_items(
    svc: Annotated[WriteService, Depends(get_service)],
    project_id: str | None = None,
    tag_ids: list[str] | None = None,
    is_task: bool | None = None,
    done: bool | None = None,
    due_before: str | None = None,
    due_after: str | None = None,
    include_snoozed: bool = False,
    include_archived: bool = False,
    ready_only: bool = False,
    limit: int = 100,
    offset: int = 0,
    order_by: str = "updated",
    order: str = "desc",
    source: str | None = None,
    cursor: str | None = None,
    compact: bool = False,
    no_project: bool = False,
    assigned_to_me: bool | None = None,
    updated_before: str | None = None,
    created_after: str | None = None,
    done_after: str | None = None,
    has_due: bool | None = None,
) -> ItemsListResponse:
    """Filter items by the provided dimensions."""
    multi_source_only = {
        "assigned_to_me": assigned_to_me,
        "updated_before": updated_before,
        "created_after": created_after,
        "done_after": done_after,
        "has_due": has_due,
    }
    for name, value in multi_source_only.items():
        if value is not None:
            require_aggregator(svc, what=f"the {name} filter")
    offset = clip_offset(offset)
    limit = clip_limit(limit)
    validated_order_by, validated_order = _validate_order(order_by, order)
    after = decode_cursor(cursor, validated_order_by, validated_order) if cursor else None
    query = ItemQuery(
        project_id=as_project_id(project_id),
        tag_ids=frozenset(TagId(t) for t in (tag_ids or ())),
        is_task=is_task,
        done=done,
        due_before=parse_when(due_before) if due_before else None,
        due_after=parse_when(due_after) if due_after else None,
        include_snoozed=include_snoozed,
        include_archived=include_archived,
        ready_only=ready_only,
        no_project=no_project,
        assigned_to_me=assigned_to_me,
        updated_before=parse_when(updated_before) if updated_before else None,
        created_after=parse_when(created_after) if created_after else None,
        done_after=parse_when(done_after) if done_after else None,
        has_due=has_due,
        limit=limit + 1,  # one extra row tells us whether another page exists
        offset=0 if after else offset,
        order_by=validated_order_by,
        order=validated_order,
        after=after,
    )
    if after is not None:
        require_aggregator(svc, what="cursor paging")
    fetched = await svc.find_items(query, source=source)
    has_more = len(fetched) > limit
    items = fetched[:limit]
    next_cursor = (
        encode_cursor(
            validated_order_by,
            validated_order,
            _sort_value(items[-1], validated_order_by),
            str(items[-1].id),
        )
        if has_more
        else None
    )
    return ItemsListResponse(
        items=[serialize_item(i, compact=compact) for i in items],
        truncated=has_more,
        next_offset=(offset + len(items)) if has_more else None,
        next_cursor=next_cursor,
        has_more=has_more,
    )


@router.post(
    "/api/get-items",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Read several items in one call. Pass ids (up to 100); items come back in the order "
        "given and unknown ids are skipped. Use it instead of calling get_item in a loop."
    ),
)
async def get_items(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    ids: Annotated[list[str], Body(embed=True)],
    compact: Annotated[bool, Body(False, embed=True)] = False,
) -> ItemsListResponse:
    """Batch read by id."""
    if len(ids) > MAX_BATCH_IDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_BATCH_IDS} ids per call")
    items = await agg.items_by_ids([str(as_item_id(i)) for i in ids])
    return ItemsListResponse(
        items=[serialize_item(i, compact=compact) for i in items],
        truncated=False,
        total=len(items),
    )


@router.post(
    "/api/find-by-external",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Resolve a provider id to the local item without searching: source is github, azure, "
        "notion or todoist, external_id is the provider's own id (for example 'acme/web#501' "
        "or an Azure work item number). Returns {item: null} when it is not synced."
    ),
)
async def find_by_external(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    source: Annotated[str, Body(embed=True)],
    external_id: Annotated[str, Body(embed=True)],
) -> ItemLookupResponse:
    """Local item for a ``(source, external_id)`` pair."""
    agg.require_source(source)
    item = await agg.find_item_by_external(source, external_id)
    return ItemLookupResponse(item=None if item is None else serialize_item(item))


@router.post(
    "/api/summarize",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Group-by counts in SQL. group_by is one or two of: source, project, status "
        "(done / overdue / waiting / open), assignee, tag, due_week, created_month, done_week. "
        "Each row gives count, open, done, overdue and waiting; items with no value fall in a "
        "named bucket (No project, Unassigned, No due date, No tag, Not done). Optional source "
        "and is_task filters. Example: {group_by: ['project', 'status']} answers 'what is "
        "stuck in each project?'."
    ),
)
async def summarize(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    group_by: Annotated[list[str], Body(embed=True)],
    source: Annotated[str | None, Body(None, embed=True)] = None,
    is_task: Annotated[bool | None, Body(None, embed=True)] = None,
) -> SummaryResponse:
    """Counts grouped by one or two dimensions."""
    rows = await agg.summarize(group_by, source=source, is_task=is_task)
    return SummaryResponse(group_by=group_by, rows=[SummaryRowResponse(**r) for r in rows])


@router.get(
    "/api/stats",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Workspace overview for planning: total items, counts by source and by project "
        "(total / open / done) and items created and completed per day for the last `days` "
        "days (default 14). Optional source filter."
    ),
)
async def stats(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    source: str | None = None,
    days: int = 14,
) -> StatsResponse:
    """Aggregated counts, computed in SQL."""
    if not 1 <= days <= 365:
        raise ValidationError(field="days", reason="must be between 1 and 365")
    data = await agg.stats(source=source, days=days)
    return StatsResponse(**data)


def _sort_value(item: Item, order_by: str) -> str:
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


@router.get(
    "/api/search",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Full-text search across item title and body. Returns matching live "
        "items, each with a highlighted snippet excerpt ([term] marks matches). "
        "Paginated: limit/offset (defaults: 50/0); limits above 500 are clipped. "
        "If truncated=true, more matches exist — call again with "
        "offset=next_offset for the next page. (No `total` here — FTS does not "
        "surface a match count cheaply.) The response also lists `searched_sources`: each "
        "source covered by the index with its state (ok/stale/failing) and seconds since its last "
        "sync, so you can tell the user what the results could not include (comments, unsynced "
        "repos, a failing sync). When nothing local matches, `remote_hits` lists live provider "
        "results that were never synced (synced=false); import one with import_remote. Pass "
        "remote=off to skip that, remote=always to also search providers when there are hits."
    ),
)
@router.post("/api/search")
async def search(
    svc: Annotated[WriteService, Depends(get_service)],
    text: str,
    limit: int = 50,
    offset: int = 0,
    source: str | None = None,
    compact: bool = False,
    remote: str = "auto",
) -> SearchResponse:
    """Full-text search across item title and body, with highlighted snippets."""
    limit = clip_limit(limit)
    offset = clip_offset(offset)
    # Page in SQL (LIMIT/OFFSET); overfetch by one row to detect another page without a count.
    hits = await svc.search_with_snippets(text, limit=limit + 1, offset=offset, source=source)
    window = hits[:limit]
    truncated = len(hits) > limit
    remote_hits: list[RemoteHitResponse] = []
    remote_status: dict[str, str] = {}
    if (
        isinstance(svc, AggregatorService)
        and remote != "off"
        and offset == 0
        and (remote == "always" or not window)
        and svc.has_remote_search()
    ):
        found = await svc.remote_search(
            text, limit=min(limit, 10), only=[source] if source else None
        )
        remote_hits = [RemoteHitResponse(**asdict(h)) for h in found.hits]
        remote_status = found.sources
    suggestion, suggestion_count = (
        await _did_you_mean(svc, text, source) if not window and offset == 0 else (None, None)
    )
    return SearchResponse(
        did_you_mean=suggestion,
        did_you_mean_count=suggestion_count,
        items=[
            ItemWithSnippetResponse(
                **serialize_item(h.item, compact=compact).model_dump(), snippet=h.snippet
            )
            for h in window
        ],
        truncated=truncated,
        next_offset=(offset + len(window)) if truncated else None,
        searched_sources=await _searched_sources(svc, source),
        remote_hits=remote_hits,
        remote_status=remote_status,
    )


@router.post(
    "/api/import-remote",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Import one item that search found in a provider but that was never synced (a "
        "`remote_hits` entry from search). Pass its `source` and `external_id`; it becomes a "
        "normal item with its own id."
    ),
)
async def import_remote(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    source: Annotated[str, Body(embed=True)],
    external_id: Annotated[str, Body(embed=True)],
) -> ItemResponse:
    """Store a provider item in the cache and return it."""
    item_id = await svc.import_remote(source, external_id)
    return serialize_item((await svc.get_item(as_item_id(item_id))).item)


async def _did_you_mean(
    svc: WriteService, text: str, source: str | None
) -> tuple[str | None, int | None]:
    """A close spelling of a single misspelled word, if it finds results; else (None, None)."""
    words = [w for w in text.split() if ":" not in w and not w.startswith("#") and len(w) >= 4]
    if len(words) != 1 or not isinstance(svc, AggregatorService):
        return None, None
    rows = await svc.cache.find_item_rows(limit=2000)
    vocabulary = {w.lower() for r in rows for w in re.findall(r"[^\W_]{4,}", str(r["title"]))}
    for candidate in difflib.get_close_matches(
        words[0].lower(), sorted(vocabulary), n=3, cutoff=0.75
    ):
        if candidate == words[0].lower():
            continue
        hits = await svc.search(candidate, limit=50, source=source)
        if hits:
            return candidate, len(hits)
    return None, None


async def _searched_sources(svc: WriteService, only: str | None) -> list[SearchedSourceResponse]:
    """Which sources the index covers and how fresh each one is (aggregator mode only)."""
    if not isinstance(svc, AggregatorService):
        return []
    out: list[SearchedSourceResponse] = []
    for card in await svc.list_sources():
        if card.unconfigured or (only is not None and card.name != only):
            continue
        state = {"red": "failing", "amber": "stale"}.get(card.health, "ok")
        out.append(
            SearchedSourceResponse(
                name=str(card.name), state=state, last_sync_age_secs=card.last_sync_age_secs
            )
        )
    return out


@router.post(
    "/api/agent-context",
    expose_as_mcp_tool=True,
    mcp_description=(
        "One-shot LLM briefing: overdue, due_today, assigned_to_me, inbox, stale, plus "
        "snoozed_waking_today, recently_done, source health and counts. Deduplicated by item id "
        "(an overdue assigned-to-me item appears only under overdue). Use as the FIRST call when "
        "answering 'what's on my plate' — saves chaining 5+ tools. Example: user asks "
        "'anything urgent?' → call agent_context, then narrate the overdue + due_today "
        "buckets and mention the count of assigned_to_me items."
    ),
)
async def agent_context(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
) -> AgentContextResponse:
    """One-shot LLM briefing across overdue / due-today / assigned / inbox / stale."""
    ctx = await svc.agent_context()
    return serialize_agent_context(ctx)


# HTTP-only.
@router.get("/api/backend-info")
@router.post("/api/backend-info")
async def backend_info(
    svc: Annotated[WriteService, Depends(get_service)],
) -> BackendInfoResponse:
    """Return the active backend identity.

    Per-adapter extra fields (github: repo/owner, azure: org/project, etc.)
    ride through via the model's ``extra="allow"`` config.
    """
    payload = await svc.backend_info()
    return BackendInfoResponse.model_validate(payload)


__all__ = ["router"]
