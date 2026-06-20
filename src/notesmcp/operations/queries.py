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
from notesmcp.core.models import ItemQuery
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.dates import parse_when, require_when
from notesmcp.registry import operation
from notesmcp.serialization import serialize_item

WriteService = AggregatorService | ItemService


@operation(
    name="today",
    description=(
        "Daily triage view. Returns four buckets: overdue, due_today, "
        "snoozed_waking_today, recently_done (last 24h)."
    ),
)
async def today(svc: WriteService) -> dict[str, Any]:
    """Return today's overdue / due / waking / recently-done buckets."""
    buckets = await svc.today()
    return {
        "overdue": [serialize_item(i) for i in buckets.overdue],
        "due_today": [serialize_item(i) for i in buckets.due_today],
        "snoozed_waking_today": [serialize_item(i) for i in buckets.snoozed_waking_today],
        "recently_done": [serialize_item(i) for i in buckets.recently_done],
    }


@operation(
    name="inbox",
    description="Items with no project, not snoozed, not archived.",
)
async def inbox(svc: WriteService) -> dict[str, Any]:
    """Return items with no project assignment."""
    return {"items": [serialize_item(i) for i in await svc.inbox()]}


@operation(
    name="review",
    description=(
        "Weekly review buckets since a date. Returns created, completed, "
        "still_open, and stale (open + not updated since 'since')."
    ),
)
async def review(svc: WriteService, since: str) -> dict[str, Any]:
    """Return the review buckets since the given timestamp."""
    when = require_when("since", since)
    b = await svc.review(since=when)
    return {
        "created": [serialize_item(i) for i in b.created],
        "completed": [serialize_item(i) for i in b.completed],
        "still_open": [serialize_item(i) for i in b.still_open],
        "stale": [serialize_item(i) for i in b.stale],
    }


@operation(
    name="ready_to_work",
    description=(
        "Open tasks whose every blocker is already done. Useful for "
        "'what should I pick up next?'. Returns {items: [...]}."
    ),
)
async def ready_to_work(svc: WriteService) -> dict[str, Any]:
    """Return open tasks whose blockers are all done."""
    items = await svc.ready_to_work()
    return {"items": [serialize_item(i) for i in items]}


@operation(
    name="stale_tasks",
    description=(
        "Open tasks not updated in min_age_days. Helps spot abandoned work. Returns {items: [...]}."
    ),
)
async def stale_tasks(svc: WriteService, min_age_days: int = 14) -> dict[str, Any]:
    """Return open tasks idle for at least ``min_age_days``."""
    items = await svc.stale_open_tasks(min_age_days=min_age_days)
    return {"items": [serialize_item(i) for i in items]}


@operation(
    name="recent_activity",
    description=(
        "Last N item events across the workspace: created / completed / archived / "
        "edited. Returns {events: [{kind, item_id, title, occurred_at}, ...]} "
        "ordered newest first. Defaults to limit=10."
    ),
)
async def recent_activity(svc: WriteService, limit: int = 10) -> dict[str, Any]:
    """Return the last ``limit`` item events newest-first."""
    events = await svc.recent_activity(limit=limit)
    return {
        "events": [
            {
                "kind": e.kind,
                "item_id": e.item_id,
                "title": e.title,
                "occurred_at": e.occurred_at.isoformat(),
            }
            for e in events
        ]
    }


@operation(
    name="find_items",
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
    query = ItemQuery(
        project_id=project_id,  # type: ignore[arg-type]
        tag_ids=frozenset(tag_ids or ()),  # type: ignore[arg-type]
        is_task=is_task,
        done=done,
        due_before=parse_when(due_before) if due_before else None,
        due_after=parse_when(due_after) if due_after else None,
        include_snoozed=include_snoozed,
        include_archived=include_archived,
        ready_only=ready_only,
        limit=limit,
        offset=offset,
        order_by=order_by,  # type: ignore[arg-type]
        order=order,  # type: ignore[arg-type]
    )
    items = await svc.find_items(query, source=source)
    return {
        "items": [serialize_item(i) for i in items],
        "truncated": len(items) >= query.limit,
    }


@operation(
    name="search",
    description=("Full-text search across item title and body. Returns matching live items only."),
)
async def search(
    svc: WriteService,
    text: str,
    limit: int = 50,
    source: str | None = None,
) -> dict[str, Any]:
    """Full-text search across item title and body."""
    items = await svc.search(text, limit=limit, source=source)
    return {"items": [serialize_item(i) for i in items]}


@operation(
    name="backend_info",
    description=(
        "Identity of the active storage backend: {backend, identity, is_remote}. "
        "identity is a secrets-free dict (e.g. {repo: owner/name} for github)."
    ),
)
async def backend_info(svc: WriteService) -> dict[str, Any]:
    """Return the active backend identity."""
    return await svc.backend_info()  # type: ignore[return-value]
