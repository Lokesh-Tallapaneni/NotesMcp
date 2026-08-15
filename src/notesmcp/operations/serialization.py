"""Shared serializers for Item, Project, and SourceStatus domain objects.

Lives in ``operations/`` because 10 of the 11 consumers are operation
modules; the sole outsider is ``web/routes/main.py`` which already imports
from ``operations`` for other reasons, so no new dependency edge forms (F22).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any

from notesmcp.aggregator.provider import SourceCard, SourceStatus, SyncResult
from notesmcp.aggregator.service import AgentContext, BulkResult
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, Item, ItemQuery, Project


def serialize_project(p: Project) -> dict[str, Any]:
    d = asdict(p)
    d["created_at"] = p.created_at.isoformat()
    d["updated_at"] = p.updated_at.isoformat()
    return d


def serialize_item(item: Item) -> dict[str, Any]:
    d = asdict(item)
    d["tag_ids"] = sorted(d["tag_ids"])  # frozenset -> list
    for k in ("created_at", "updated_at", "done_at", "due_at", "snoozed_until"):
        v = d.get(k)
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


def serialize_source_status(s: SourceStatus) -> dict[str, Any]:
    """Canonical wire shape for SourceStatus.

    Used by both source_status and <backend>_sync_status. This function is
    the single source of truth so a new SourceStatus field shows up in both
    endpoints by construction.
    """
    return {
        "name": s.name,
        "last_sync_at": s.last_sync_at.isoformat() if s.last_sync_at else None,
        "items_cached": s.items_cached,
        "ratelimit_remaining": s.ratelimit_remaining,
        "ratelimit_resets_at": s.ratelimit_resets_at.isoformat() if s.ratelimit_resets_at else None,
        "last_error": s.last_error,
        "next_retry_after": s.next_retry_after.isoformat() if s.next_retry_after else None,
    }


def serialize_source_card(card: SourceCard) -> dict[str, Any]:
    """Canonical wire shape for SourceCard (list_sources rows)."""
    return {
        "name": card.name,
        "identity": card.identity,
        "is_remote": card.is_remote,
        "items_total": card.items_total,
        "assigned_to_me": card.assigned_to_me,
        "last_sync_at": card.last_sync_at.isoformat() if card.last_sync_at else None,
        "last_sync_age_secs": card.last_sync_age_secs,
        "health": card.health,
        "error": card.error,
    }


def serialize_agent_context(ctx: AgentContext) -> dict[str, Any]:
    """Canonical wire shape for the agent_context briefing."""
    return {
        "generated_at": ctx.generated_at,
        "overdue": [serialize_item(i) for i in ctx.overdue],
        "due_today": [serialize_item(i) for i in ctx.due_today],
        "snoozed_waking_today": [serialize_item(i) for i in ctx.snoozed_waking_today],
        "recently_done": [serialize_item(i) for i in ctx.recently_done],
        "inbox": [serialize_item(i) for i in ctx.inbox],
        "assigned_to_me": [serialize_item(i) for i in ctx.assigned_to_me],
        "stale": [serialize_item(i) for i in ctx.stale],
        "sources": [serialize_source_card(c) for c in ctx.sources],
        "counts": {
            "overdue": ctx.counts.overdue,
            "due_today": ctx.counts.due_today,
            "inbox": ctx.counts.inbox,
            "assigned_to_me": ctx.counts.assigned_to_me,
            "stale": ctx.counts.stale,
            "sources_healthy": ctx.counts.sources_healthy,
            "sources_amber": ctx.counts.sources_amber,
            "sources_red": ctx.counts.sources_red,
            "sources_grey": ctx.counts.sources_grey,
        },
        "partial": ctx.partial,
    }


def serialize_bulk_result(result: BulkResult) -> dict[str, Any]:
    """Canonical wire shape for a BulkResult (bulk_snooze / bulk_archive / bulk_tag)."""
    return {
        "matched": result.matched,
        "applied": result.applied,
        "skipped": result.skipped,
        "skipped_items": [
            {"item_id": s.item_id, "source": s.source, "reason": s.reason}
            for s in result.skipped_items
        ],
        "duration_ms": result.duration_ms,
    }


def serialize_sync_result(result: SyncResult) -> dict[str, Any]:
    """Canonical wire shape for a SyncResult (sync_source / sync_all)."""
    return {
        "items_upserted": result.items_upserted,
        "items_deleted": result.items_deleted,
        "duration_ms": result.duration_ms,
        "outcome": result.outcome,
        "error": result.error,
    }


def item_query_from_request(payload: dict[str, Any]) -> tuple[ItemQuery, str | None]:
    """Build an ItemQuery from the same dict shape `find_items` accepts.

    Returns (query, source). `source` is not an `ItemQuery` field — it's a
    separate kwarg on the aggregator's find/bulk methods.
    """
    due_before = payload.get("due_before")
    due_after = payload.get("due_after")
    source = payload.get("source")
    order_by = payload.get("order_by", "updated")
    if order_by not in ORDER_BY_COLUMN:
        raise ValidationError(
            field="order_by",
            reason=f"must be one of {sorted(ORDER_BY_COLUMN)}; got {order_by!r}",
        )
    order = payload.get("order", "desc")
    if order not in ORDER_DIRECTION:
        raise ValidationError(
            field="order",
            reason=f"must be one of {sorted(ORDER_DIRECTION)}; got {order!r}",
        )
    query = ItemQuery(
        project_id=payload.get("project_id"),
        tag_ids=frozenset(payload.get("tag_ids") or ()),
        is_task=payload.get("is_task"),
        done=payload.get("done"),
        due_before=parse_when(due_before) if due_before else None,
        due_after=parse_when(due_after) if due_after else None,
        include_snoozed=bool(payload.get("include_snoozed", False)),
        include_archived=bool(payload.get("include_archived", False)),
        ready_only=bool(payload.get("ready_only", False)),
        limit=int(payload.get("limit", 100)),
        offset=int(payload.get("offset", 0)),
        order_by=order_by,
        order=order,
    )
    return query, source


__all__ = [
    "item_query_from_request",
    "serialize_agent_context",
    "serialize_bulk_result",
    "serialize_item",
    "serialize_project",
    "serialize_source_card",
    "serialize_source_status",
    "serialize_sync_result",
]
