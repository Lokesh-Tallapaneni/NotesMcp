"""Read-side query operations.

MCP-only operations use plain Python defaults rather than ``Body(...)``
markers. Veloce's MCP argument binding does not propagate a marker's
``default=`` value onto the handler kwarg for a pure ``@app.mcp_tool``
(no HTTP route), so a missing argument arrives as ``None`` instead of
the documented default. Routed operations (see ``items.py``) keep
``Body`` markers because the HTTP body resolver uses them.
"""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.dates import parse_when, require_when
from notesmcp.core.ids import TagId, as_project_id
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, ItemQuery, Order, OrderBy
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_agent_context, serialize_item
from notesmcp.registry import operation

WriteService = AggregatorService | ItemService

# Server-side pagination caps for the list-style read ops. Every dashboard
# and enumeration op honours these so a hostile or accidental huge result
# set can't grow the JSON payload past a few MB. Overrideable per-call up
# to MAX_LIMIT; anything larger is clipped and reported via `truncated`.
DEFAULT_LIMIT = 100
MAX_LIMIT = 500


def _clip_limit(limit: int) -> int:
    """Clamp an operator-supplied limit to [1, MAX_LIMIT]."""
    return max(1, min(limit, MAX_LIMIT))


@operation(
    name="today",
    methods=("GET", "POST"),  # GET is canonical (read); POST is a deprecation-window alias
    description=(
        "Daily triage view. Returns four buckets: overdue, due_today, "
        "snoozed_waking_today, recently_done (last 24h). Each bucket is capped "
        "at 500 rows; the per-bucket `truncated` flags say when the cap hit."
    ),
)
async def today(svc: WriteService) -> dict[str, Any]:
    """Return today's overdue / due / waking / recently-done buckets."""
    buckets = await svc.today()
    cap = MAX_LIMIT
    return {
        "overdue": [serialize_item(i) for i in buckets.overdue[:cap]],
        "due_today": [serialize_item(i) for i in buckets.due_today[:cap]],
        "snoozed_waking_today": [
            serialize_item(i) for i in buckets.snoozed_waking_today[:cap]
        ],
        "recently_done": [serialize_item(i) for i in buckets.recently_done[:cap]],
        "truncated": {
            "overdue": len(buckets.overdue) > cap,
            "due_today": len(buckets.due_today) > cap,
            "snoozed_waking_today": len(buckets.snoozed_waking_today) > cap,
            "recently_done": len(buckets.recently_done) > cap,
        },
    }


@operation(
    name="inbox",
    expose_as_mcp_tool=False,  # HTTP-only; agents use find_items/sources instead
    methods=("GET", "POST"),  # GET is canonical (read); POST is a deprecation-window alias
    description=(
        "Items with no project, not snoozed, not archived. Paginated with "
        "limit/offset (defaults: limit=100, offset=0)."
    ),
)
async def inbox(
    svc: WriteService,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> dict[str, Any]:
    """Return items with no project assignment."""
    limit = _clip_limit(limit)
    items = await svc.inbox()
    window = items[offset : offset + limit]
    return {
        "items": [serialize_item(i) for i in window],
        "truncated": len(items) > offset + limit,
    }


@operation(
    name="review",
    methods=("GET", "POST"),  # GET is canonical (read); POST is a deprecation-window alias
    description=(
        "Weekly review buckets since a date. Returns created, completed, "
        "still_open, stale — each capped at 500. Per-bucket `truncated` flags "
        "indicate when the cap hit."
    ),
)
async def review(svc: WriteService, since: str) -> dict[str, Any]:
    """Return the review buckets since the given timestamp."""
    when = require_when("since", since)
    b = await svc.review(since=when)
    cap = MAX_LIMIT
    return {
        "created": [serialize_item(i) for i in b.created[:cap]],
        "completed": [serialize_item(i) for i in b.completed[:cap]],
        "still_open": [serialize_item(i) for i in b.still_open[:cap]],
        "stale": [serialize_item(i) for i in b.stale[:cap]],
        "truncated": {
            "created": len(b.created) > cap,
            "completed": len(b.completed) > cap,
            "still_open": len(b.still_open) > cap,
            "stale": len(b.stale) > cap,
        },
    }


@operation(
    name="ready_to_work",
    expose_as_mcp_tool=False,  # HTTP-only; agents use find_items/sources instead
    methods=("GET", "POST"),  # GET is canonical (read); POST is a deprecation-window alias
    description=(
        "Open tasks whose every blocker is already done. Useful for "
        "'what should I pick up next?'. Paginated: limit/offset (defaults: 100/0)."
    ),
)
async def ready_to_work(
    svc: WriteService,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> dict[str, Any]:
    """Return open tasks whose blockers are all done."""
    limit = _clip_limit(limit)
    items = await svc.ready_to_work()
    window = items[offset : offset + limit]
    return {
        "items": [serialize_item(i) for i in window],
        "truncated": len(items) > offset + limit,
    }


@operation(
    name="stale_tasks",
    expose_as_mcp_tool=False,  # HTTP-only; agents use find_items/sources instead
    methods=("GET", "POST"),  # GET is canonical (read); POST is a deprecation-window alias
    description=(
        "Open tasks not updated in min_age_days. Helps spot abandoned work. "
        "Paginated: limit/offset (defaults: 100/0)."
    ),
)
async def stale_tasks(
    svc: WriteService,
    min_age_days: int = 14,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> dict[str, Any]:
    """Return open tasks idle for at least ``min_age_days``."""
    limit = _clip_limit(limit)
    items = await svc.stale_open_tasks(min_age_days=min_age_days)
    window = items[offset : offset + limit]
    return {
        "items": [serialize_item(i) for i in window],
        "truncated": len(items) > offset + limit,
    }


@operation(
    name="recent_activity",
    expose_as_mcp_tool=False,  # HTTP-only; agents use find_items/sources instead
    methods=("GET", "POST"),  # GET is canonical (read); POST is a deprecation-window alias
    description=(
        "Last N item events across the workspace: created / completed / archived / "
        "edited. Returns {events: [{kind, item_id, title, occurred_at}, ...], "
        "truncated} ordered newest first. Defaults: limit=10, offset=0."
    ),
)
async def recent_activity(
    svc: WriteService,
    limit: int = 10,
    offset: int = 0,
) -> dict[str, Any]:
    """Return the last ``limit`` item events newest-first."""
    limit = _clip_limit(limit)
    # Overfetch to size the truncated flag without a second query; the extra
    # row is discarded before serialization.
    events = await svc.recent_activity(limit=offset + limit + 1)
    window = events[offset : offset + limit]
    return {
        "events": [
            {
                "kind": e.kind,
                "item_id": e.item_id,
                "title": e.title,
                "occurred_at": e.occurred_at.isoformat(),
            }
            for e in window
        ],
        "truncated": len(events) > offset + limit,
    }


def _validate_order(order_by: str, order: str) -> tuple[OrderBy, Order]:
    """Validate wire order params against the allowed literals (422 on bad input)."""
    from typing import cast

    from notesmcp.core.errors import ValidationError

    if order_by not in ORDER_BY_COLUMN:
        raise ValidationError(field="order_by", reason=f"must be one of {sorted(ORDER_BY_COLUMN)}")
    if order not in ORDER_DIRECTION:
        raise ValidationError(field="order", reason=f"must be one of {sorted(ORDER_DIRECTION)}")
    return cast(OrderBy, order_by), cast(Order, order)


@operation(
    name="find_items",
    methods=("GET", "POST"),  # GET is canonical (read); POST is a deprecation-window alias
    description=(
        "Filter items by project, tags, task/done flags, due window, etc. "
        "Returns {items, truncated}. Use this for any list-style read. Defaults "
        "hide archived items and snoozed items."
    ),
)
async def find_items(
    svc: WriteService,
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
) -> dict[str, Any]:
    """Filter items by the provided dimensions."""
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
    return {
        "items": [serialize_item(i) for i in items],
        "truncated": len(items) >= query.limit,
    }


@operation(
    name="search",
    methods=("GET", "POST"),  # GET is canonical (read); POST is a deprecation-window alias
    description=(
        "Full-text search across item title and body. Returns matching live "
        "items, each with a highlighted snippet excerpt ([term] marks matches). "
        "Paginated: limit/offset (defaults: 50/0); limits above 500 are clipped."
    ),
)
async def search(
    svc: WriteService,
    text: str,
    limit: int = 50,
    offset: int = 0,
    source: str | None = None,
) -> dict[str, Any]:
    """Full-text search across item title and body, with highlighted snippets."""
    limit = _clip_limit(limit)
    # Overfetch by one to detect additional pages without a count query.
    hits = await svc.search_with_snippets(text, limit=offset + limit + 1, source=source)
    window = hits[offset : offset + limit]
    return {
        "items": [{**serialize_item(h.item), "snippet": h.snippet} for h in window],
        "truncated": len(hits) > offset + limit,
    }


@operation(
    name="agent_context",
    description=(
        "One-shot LLM briefing: overdue, due_today, assigned_to_me, inbox, stale, plus "
        "snoozed_waking_today, recently_done, source health and counts. Deduplicated by item id "
        "(an overdue assigned-to-me item appears only under overdue). Use as the FIRST call when "
        "answering 'what's on my plate' — saves chaining 5+ tools. Example: user asks "
        "'anything urgent?' → call agent_context, then narrate the overdue + due_today "
        "buckets and mention the count of assigned_to_me items."
    ),
    requires_aggregator=True,
)
async def agent_context(svc: AggregatorService) -> dict[str, Any]:
    """One-shot LLM briefing across overdue / due-today / assigned / inbox / stale.

    Folded here from the retired ``operations/agent.py`` (F21) — it is a
    read/briefing operation and belongs beside the other briefing-shaped
    queries; a whole module for one 3-line handler was thinner than the
    package's other members.
    """
    ctx = await svc.agent_context()
    return serialize_agent_context(ctx)


@operation(
    name="backend_info",
    expose_as_mcp_tool=False,  # HTTP-only; agents use find_items/sources instead
    methods=("GET", "POST"),  # GET is canonical (read); POST is a deprecation-window alias
    description=(
        "Identity of the active storage backend: {backend, identity, is_remote}. "
        "identity is a secrets-free dict (e.g. {repo: owner/name} for github)."
    ),
)
async def backend_info(svc: WriteService) -> dict[str, Any]:
    """Return the active backend identity."""
    return await svc.backend_info()  # type: ignore[return-value]
