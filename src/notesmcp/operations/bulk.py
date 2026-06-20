"""Bulk mutation operations across the aggregator."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator.service import AggregatorService
from notesmcp.mcp_server.dates import require_when
from notesmcp.registry import operation
from notesmcp.serialization import item_query_from_request, serialize_bulk_result


@operation(
    name="bulk_snooze",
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
