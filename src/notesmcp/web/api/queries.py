"""Read-side query operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import require_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.security.scope import require_scope
from notesmcp.services import items as item_service
from notesmcp.services.agent_context import agent_context
from notesmcp.services.changes import latest_changes
from notesmcp.services.guards import require_source
from notesmcp.services.item_queries import read_items
from notesmcp.services.pagination import (
    MAX_LIMIT,
    clip_limit,
    offset_page,
    query_fingerprint,
    read_offset_cursor,
)
from notesmcp.web.deps import WriteService, get_aggregator, get_service
from notesmcp.web.schemas import (
    ActivityEventResponse,
    AgentContextResponse,
    AssigneesResponse,
    ItemResponse,
    ItemsListResponse,
    RecentActivityResponse,
    ReviewResponse,
    StatsResponse,
    SummaryResponse,
    SummaryRowResponse,
    TodayResponse,
)
from notesmcp.web.serialization import (
    serialize_agent_context,
    serialize_buckets,
    serialize_item_rows,
    serialize_rows,
)

router = APIRouter(prefix="/queries", tags=["queries"])


@router.get(
    "/today",
    expose_as_mcp_tool=True,
    summary="Today",
    mcp_description=(
        "Daily triage: overdue, due_today, snoozed_waking_today, recently_done (24h) and "
        "planned_today (tasks planned for today or an earlier day, with no deadline). Each "
        "bucket shows at most 500; `truncated` and `totals` per bucket. For the rest, page "
        "find_items with the same filter."
    ),
)
async def get_today(svc: Annotated[WriteService, Depends(get_service)]) -> TodayResponse:
    """Return today's overdue / due / waking / recently-done buckets."""
    buckets = await svc.today()
    cap = MAX_LIMIT
    rows = await serialize_buckets(
        svc,
        {
            "overdue": buckets.overdue[:cap],
            "due_today": buckets.due_today[:cap],
            "snoozed_waking_today": buckets.snoozed_waking_today[:cap],
            "recently_done": buckets.recently_done[:cap],
            "planned_today": buckets.planned_today[:cap],
        },
    )
    return TodayResponse(
        **rows,
        truncated={
            "overdue": len(buckets.overdue) > cap,
            "due_today": len(buckets.due_today) > cap,
            "snoozed_waking_today": len(buckets.snoozed_waking_today) > cap,
            "recently_done": len(buckets.recently_done) > cap,
            "planned_today": len(buckets.planned_today) > cap,
        },
        totals={
            "overdue": len(buckets.overdue),
            "due_today": len(buckets.due_today),
            "snoozed_waking_today": len(buckets.snoozed_waking_today),
            "recently_done": len(buckets.recently_done),
            "planned_today": len(buckets.planned_today),
        },
    )


@router.get(
    "/review",
    expose_as_mcp_tool=True,
    summary="Review queue",
    mcp_description=(
        "Weekly review since a date: created, completed, still_open and stale, each at most "
        "`limit` items (max 500), with `truncated` and `totals` per bucket. compact=true "
        "returns short body previews."
    ),
)
async def get_review(
    svc: Annotated[WriteService, Depends(get_service)],
    since: str,
    limit: int = MAX_LIMIT,
    compact: bool = False,
) -> ReviewResponse:
    """Return the review buckets since the given timestamp."""
    when = require_when("since", since, day=svc.local_day)
    cap = clip_limit(limit)
    b = await svc.review(since=when)
    buckets = {
        "created": b.created,
        "completed": b.completed,
        "still_open": b.still_open,
        "stale": b.stale,
    }
    totals = b.totals or {name: len(items) for name, items in buckets.items()}
    shown = await serialize_buckets(
        svc, {name: items[:cap] for name, items in buckets.items()}, compact
    )
    return ReviewResponse(
        **shown,
        truncated={name: totals[name] > len(shown[name]) for name in buckets},
        totals=dict(totals),
    )


@router.get(
    "/recent-activity",
    expose_as_mcp_tool=True,
    summary="List activity",
    mcp_description=(
        "Workspace change feed, newest first; pass next_cursor back as cursor until it is null."
    ),
)
async def list_activity(
    svc: Annotated[WriteService, Depends(get_service)],
    limit: int = 10,
    cursor: str | None = None,
) -> RecentActivityResponse:
    """Return the last ``limit`` item events newest-first."""
    limit = clip_limit(limit)
    query = query_fingerprint("list_activity")
    events = await svc.recent_activity(limit=read_offset_cursor(cursor, query) + limit + 1)
    page = offset_page(events, cursor, limit, query)
    window = page.window
    latest = await latest_changes(svc, [str(e.item_id) for e in window])
    return RecentActivityResponse(
        items=[
            ActivityEventResponse(
                kind=e.kind,
                item_id=str(e.item_id),
                item_title=e.title,
                at=e.occurred_at.isoformat(),
                actor=str(latest[str(e.item_id)]["actor_label"])
                if str(e.item_id) in latest
                else None,
            )
            for e in window
        ],
        next_cursor=page.next_cursor,
        limit=page.limit,
    )


@router.get(
    "/find-items",
    expose_as_mcp_tool=True,
    summary="Find items",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "List or search items; use it for any list read. Archived and snoozed items are hidden "
        "by default. Paging: call again with the same filters and cursor=next_cursor until "
        "next_cursor is null (stable while others edit). no_project=true is the inbox; "
        "tag_ids are ids from list_tags, tags are names; "
        "an unknown tag or project is not_found. compact=true returns short body previews. "
        "with_total=true adds `total`; with_status=true adds each task's status.\n"
        "Three other modes, each used alone (mixing with other filters is a 422):\n"
        "- ids: up to 100 items by id, in order; unknown ids are skipped\n"
        "- source + external_id: the local item for a provider id (github 'acme/web#501'); "
        "empty when not synced\n"
        "- q: full-text search, best match first, with a `snippet` per item, "
        "`searched_sources`, `did_you_mean`, and `remote_hits` (unsynced provider results; "
        "bring one in with import_item). remote=off|auto|always. No `total`."
    ),
)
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
    tags: list[str] | None = None,
    archived_only: bool | None = None,
    with_total: bool = False,
    with_status: bool = False,
    pinned: bool | None = None,
    ids: list[str] | None = None,
    external_id: str | None = None,
    q: str | None = None,
    remote: str = "auto",
) -> ItemsListResponse:
    """Filter items by the provided dimensions, or read them by ids, provider id or words (q)."""
    params = {k: v for k, v in locals().items() if k != "svc"}
    return await serialize_item_rows(svc, await read_items(svc, params), compact)


@router.get(
    "/summarize",
    expose_as_mcp_tool=True,
    summary="Summarize items",
    mcp_description=(
        "Counts grouped by one or two of: source, project, status, assignee, tag, due_week, "
        "created_month, done_week. Each row: count, open, done, overdue, waiting. "
        "{group_by: ['project', 'status']} answers 'what is stuck in each project?'."
    ),
)
async def summarize_items(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    group_by: list[str],
    source: str | None = None,
    is_task: bool | None = None,
) -> SummaryResponse:
    """Counts grouped by one or two dimensions."""
    require_source(agg, source)
    rows = await agg.summarize(group_by, source=source, is_task=is_task)
    return SummaryResponse(group_by=group_by, rows=[SummaryRowResponse(**r) for r in rows])


@router.get("/assignees")
async def assignees(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
) -> AssigneesResponse:
    """Names given to local items lately, newest first (suggestions for the assignee field)."""
    return AssigneesResponse(**await item_service.recent_assignees(agg))


@router.get(
    "/stats",
    expose_as_mcp_tool=True,
    summary="Statistics",
    mcp_description=(
        "Workspace overview: counts by source and project, and items created and completed "
        "per day for the last `days` days (1 to 365)."
    ),
)
async def get_stats(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    source: str | None = None,
    days: int = 14,
) -> StatsResponse:
    """Aggregated counts, computed in SQL."""
    if not 1 <= days <= 365:
        raise ValidationError(field="days", reason="must be between 1 and 365")
    require_source(agg, source)
    data = await agg.stats(source=source, days=days)
    return StatsResponse(**data)


@router.post(
    "/import-remote",
    expose_as_mcp_tool=True,
    summary="Import item",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Import one `remote_hits` entry from a text search (a provider item never synced) by "
        "its source and external_id; it becomes a normal item."
    ),
)
async def import_item(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    source: Annotated[str, Body(embed=True)],
    external_id: Annotated[str, Body(embed=True)],
) -> ItemResponse:
    """Store a provider item in the cache and return it."""
    require_scope("write")  # before the source lookup, so a read key learns nothing about sources
    require_source(svc, source, enabled=True)
    item_id = await svc.import_remote(source, external_id)
    return (await serialize_rows(svc, [(await svc.get_item(as_item_id(item_id))).item]))[0]


@router.get(
    "/agent-context",
    expose_as_mcp_tool=True,
    summary="Agent briefing",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "First call for 'what is on my plate?': overdue, due_today, assigned_to_me, inbox, "
        "stale, snoozed_waking_today, recently_done, source health and `counts` (full sizes). "
        "Each item appears in one bucket only. limit (1-500) per bucket; compact=true for "
        "short previews."
    ),
)
async def get_agent_context(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    limit: int | None = None,
    compact: bool = False,
) -> AgentContextResponse:
    """One-shot LLM briefing across overdue / due-today / assigned / inbox / stale."""
    ctx = await agent_context(svc, limit=None if limit is None else clip_limit(limit))
    return await serialize_agent_context(svc, ctx, compact=compact)


__all__ = ["router"]
