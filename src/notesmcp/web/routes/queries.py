"""Read-side query operations."""

from __future__ import annotations

from typing import cast

from veloce import APIRouter, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.dates import parse_when, require_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import TagId, as_project_id
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, ItemQuery, Order, OrderBy
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_agent_context, serialize_item
from notesmcp.web.guards import require_aggregator
from notesmcp.web.schemas import (
    ActivityEventResponse,
    AgentContextResponse,
    BackendInfoResponse,
    ItemsListResponse,
    ItemWithSnippetResponse,
    RecentActivityResponse,
    ReviewResponse,
    SearchResponse,
    TodayResponse,
)

WriteService = AggregatorService | ItemService

router = APIRouter(tags=["queries"])

# Server-side pagination caps for the list-style read ops. Every dashboard
# and enumeration op honours these so a hostile or accidental huge result
# set can't grow the JSON payload past a few MB. Overrideable per-call up
# to MAX_LIMIT; anything larger is clipped and reported via `truncated`.
DEFAULT_LIMIT = 100
MAX_LIMIT = 500


def _clip_limit(limit: int) -> int:
    """Clamp an operator-supplied limit to [1, MAX_LIMIT]."""
    return max(1, min(limit, MAX_LIMIT))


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
    response_model=TodayResponse,
    expose_as_mcp_tool=True,
    mcp_description=(
        "Daily triage view. Returns four buckets: overdue, due_today, "
        "snoozed_waking_today, recently_done (last 24h). Each bucket is capped "
        "at 500 rows; the per-bucket `truncated` flags say when the cap hit."
    ),
)
@router.post("/api/today", response_model=TodayResponse)
async def today(request: Request) -> TodayResponse:
    """Return today's overdue / due / waking / recently-done buckets."""
    svc: WriteService = request.app.state.service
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
    )


# HTTP-only (agents use find_items instead — this is a UI convenience endpoint).
@router.get("/api/inbox", response_model=ItemsListResponse)
@router.post("/api/inbox", response_model=ItemsListResponse)
async def inbox(
    request: Request,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> ItemsListResponse:
    """Return items with no project assignment."""
    svc: WriteService = request.app.state.service
    limit = _clip_limit(limit)
    items = await svc.inbox()
    window = items[offset : offset + limit]
    return ItemsListResponse(
        items=[serialize_item(i) for i in window],
        truncated=len(items) > offset + limit,
    )


@router.get(
    "/api/review",
    response_model=ReviewResponse,
    expose_as_mcp_tool=True,
    mcp_description=(
        "Weekly review buckets since a date. Returns created, completed, "
        "still_open, stale — each capped at 500. Per-bucket `truncated` flags "
        "indicate when the cap hit."
    ),
)
@router.post("/api/review", response_model=ReviewResponse)
async def review(request: Request, since: str) -> ReviewResponse:
    """Return the review buckets since the given timestamp."""
    svc: WriteService = request.app.state.service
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
    )


# HTTP-only.
@router.get("/api/ready-to-work", response_model=ItemsListResponse)
@router.post("/api/ready-to-work", response_model=ItemsListResponse)
async def ready_to_work(
    request: Request,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> ItemsListResponse:
    """Return open tasks whose blockers are all done."""
    svc: WriteService = request.app.state.service
    limit = _clip_limit(limit)
    items = await svc.ready_to_work()
    window = items[offset : offset + limit]
    return ItemsListResponse(
        items=[serialize_item(i) for i in window],
        truncated=len(items) > offset + limit,
    )


# HTTP-only.
@router.get("/api/stale-tasks", response_model=ItemsListResponse)
@router.post("/api/stale-tasks", response_model=ItemsListResponse)
async def stale_tasks(
    request: Request,
    min_age_days: int = 14,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> ItemsListResponse:
    """Return open tasks idle for at least ``min_age_days``."""
    svc: WriteService = request.app.state.service
    limit = _clip_limit(limit)
    items = await svc.stale_open_tasks(min_age_days=min_age_days)
    window = items[offset : offset + limit]
    return ItemsListResponse(
        items=[serialize_item(i) for i in window],
        truncated=len(items) > offset + limit,
    )


# HTTP-only.
@router.get("/api/recent-activity", response_model=RecentActivityResponse)
@router.post("/api/recent-activity", response_model=RecentActivityResponse)
async def recent_activity(
    request: Request,
    limit: int = 10,
    offset: int = 0,
) -> RecentActivityResponse:
    """Return the last ``limit`` item events newest-first."""
    svc: WriteService = request.app.state.service
    limit = _clip_limit(limit)
    events = await svc.recent_activity(limit=offset + limit + 1)
    window = events[offset : offset + limit]
    return RecentActivityResponse(
        events=[
            ActivityEventResponse(
                kind=e.kind,
                item_id=str(e.item_id),
                title=e.title,
                occurred_at=e.occurred_at.isoformat(),
            )
            for e in window
        ],
        truncated=len(events) > offset + limit,
    )


@router.get(
    "/api/find-items",
    response_model=ItemsListResponse,
    expose_as_mcp_tool=True,
    mcp_description=(
        "Filter items by project, tags, task/done flags, due window, etc. "
        "Returns {items, truncated}. Use this for any list-style read. Defaults "
        "hide archived items and snoozed items."
    ),
)
@router.post("/api/find-items", response_model=ItemsListResponse)
async def find_items(
    request: Request,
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
) -> ItemsListResponse:
    """Filter items by the provided dimensions."""
    svc: WriteService = request.app.state.service
    validated_order_by, validated_order = _validate_order(order_by, order)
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
        limit=limit,
        offset=offset,
        order_by=validated_order_by,
        order=validated_order,
    )
    items = await svc.find_items(query, source=source)
    return ItemsListResponse(
        items=[serialize_item(i) for i in items],
        truncated=len(items) >= query.limit,
    )


@router.get(
    "/api/search",
    response_model=SearchResponse,
    expose_as_mcp_tool=True,
    mcp_description=(
        "Full-text search across item title and body. Returns matching live "
        "items, each with a highlighted snippet excerpt ([term] marks matches). "
        "Paginated: limit/offset (defaults: 50/0); limits above 500 are clipped."
    ),
)
@router.post("/api/search", response_model=SearchResponse)
async def search(
    request: Request,
    text: str,
    limit: int = 50,
    offset: int = 0,
    source: str | None = None,
) -> SearchResponse:
    """Full-text search across item title and body, with highlighted snippets."""
    svc: WriteService = request.app.state.service
    limit = _clip_limit(limit)
    # Overfetch by one to detect additional pages without a count query.
    hits = await svc.search_with_snippets(text, limit=offset + limit + 1, source=source)
    window = hits[offset : offset + limit]
    return SearchResponse(
        items=[
            ItemWithSnippetResponse(**serialize_item(h.item).model_dump(), snippet=h.snippet)
            for h in window
        ],
        truncated=len(hits) > offset + limit,
    )


@router.post(
    "/api/agent-context",
    response_model=AgentContextResponse,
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
async def agent_context(request: Request) -> AgentContextResponse:
    """One-shot LLM briefing across overdue / due-today / assigned / inbox / stale."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="agent_context"
    )
    ctx = await svc.agent_context()
    return serialize_agent_context(ctx)


# HTTP-only.
@router.get("/api/backend-info", response_model=BackendInfoResponse)
@router.post("/api/backend-info", response_model=BackendInfoResponse)
async def backend_info(request: Request) -> BackendInfoResponse:
    """Return the active backend identity.

    Per-adapter extra fields (github: repo/owner, azure: org/project, etc.)
    ride through via the model's ``extra="allow"`` config.
    """
    svc: WriteService = request.app.state.service
    payload = await svc.backend_info()
    return BackendInfoResponse.model_validate(payload)


__all__ = ["router"]
