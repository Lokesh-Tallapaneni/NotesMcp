"""Bulk mutation operations across the aggregator."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import Body

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.dates import require_when
from notesmcp.core.errors import ValidationError
from notesmcp.operations.serialization import item_query_from_request, serialize_bulk_result
from notesmcp.registry import operation


@operation(
    name="bulk_snooze",
    expose_as_mcp_tool=False,  # folded into bulk_apply; HTTP route retained
    description=(
        "Snooze every item matching the query until `until`. Skips remote (read-only) items "
        "per-item with reason='read_only'. Use this instead of calling snooze N times. "
        "`query` accepts the same fields as find_items. Returns "
        "{matched, applied, skipped, skipped_items, duration_ms}."
    ),
    requires_aggregator=True,
)
async def bulk_snooze(
    svc: AggregatorService,
    query: dict[str, Any],
    until: str,
) -> dict[str, Any]:
    """Snooze every item matching `query` until `until`. Skips read-only items per-item."""
    when = require_when("until", until)
    q, source = item_query_from_request(query)
    result = await svc.bulk_snooze(query=q, until=when, source=source)
    return serialize_bulk_result(result)


@operation(
    name="bulk_archive",
    expose_as_mcp_tool=False,  # folded into bulk_apply; HTTP route retained
    description=(
        "Archive every item matching the query. Skips remote (read-only) items per-item "
        "with reason='read_only'. Use this instead of calling archive_item N times. "
        "`query` accepts the same fields as find_items. Returns "
        "{matched, applied, skipped, skipped_items, duration_ms}."
    ),
    requires_aggregator=True,
)
async def bulk_archive(
    svc: AggregatorService,
    query: dict[str, Any],
) -> dict[str, Any]:
    """Archive every item matching `query`. Skips read-only items per-item."""
    q, source = item_query_from_request(query)
    result = await svc.bulk_archive(query=q, source=source)
    return serialize_bulk_result(result)


@operation(
    name="bulk_tag",
    expose_as_mcp_tool=False,  # folded into bulk_apply; HTTP route retained
    description=(
        "Add and/or remove tags on every item matching the query. At least one of `add` or "
        "`remove` must be non-empty. Skips remote (read-only) items per-item with "
        "reason='read_only'. `query` accepts the same fields as find_items. Returns "
        "{matched, applied, skipped, skipped_items, duration_ms}."
    ),
    requires_aggregator=True,
)
async def bulk_tag(
    svc: AggregatorService,
    query: dict[str, Any],
    add: list[str] | None = None,
    remove: list[str] | None = None,
) -> dict[str, Any]:
    """Add and/or remove tags on every item matching `query`. Skips read-only items per-item."""
    q, source = item_query_from_request(query)
    result = await svc.bulk_tag(
        query=q,
        add=tuple(add or ()),
        remove=tuple(remove or ()),
        source=source,
    )
    return serialize_bulk_result(result)


@operation(
    name="bulk_apply",
    description=(
        "Apply one action to every item matching a query (same fields as "
        "find_items). Use instead of calling a per-item tool N times.\n"
        "- action=archive: archive matches\n"
        "- action=snooze: needs until (ISO/natural language)\n"
        "- action=tag: needs add and/or remove tag lists\n"
        "Remote (read-only) items are skipped per-item with reason='read_only'. "
        "Returns {matched, applied, skipped, skipped_items, duration_ms}. "
        "Example: {action: 'tag', query: {is_task: true}, add: ['triage']}."
    ),
    requires_aggregator=True,
)
async def bulk_apply(
    svc: AggregatorService,
    action: str,
    query: dict[str, Any],
    until: Annotated[str | None, Body(None, embed=True)] = None,
    add: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> dict[str, Any]:
    """Consolidated bulk action (bulk_archive/snooze/tag stay HTTP-only)."""
    q, source = item_query_from_request(query)
    if action == "archive":
        result = await svc.bulk_archive(query=q, source=source)
    elif action == "snooze":
        if not until:
            raise ValidationError(field="until", reason="required for action=snooze")
        result = await svc.bulk_snooze(query=q, until=require_when("until", until), source=source)
    elif action == "tag":
        if not add and not remove:
            raise ValidationError(field="add/remove", reason="at least one required for action=tag")
        result = await svc.bulk_tag(
            query=q, add=tuple(add or ()), remove=tuple(remove or ()), source=source
        )
    else:
        raise ValidationError(field="action", reason="must be one of archive|snooze|tag")
    return serialize_bulk_result(result)
