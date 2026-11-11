"""Domain-object → pydantic response-model converters.

One helper per canonical wire shape (Item, Project, SourceCard, SourceStatus,
SyncResult, BulkResult, AgentContext). Handlers call these and return the
model; Veloce handles JSON serialization. Single source of truth for the
wire representation so a dataclass field change surfaces here (typed) rather
than as an "API is missing X" bug.

``item_query_from_request`` stays here — same-shape parser for the bulk-op
request payload.
"""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator import AgentContext, BulkResult
from notesmcp.aggregator.provider import SourceCard, SourceStatus, SyncResult
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, Item, ItemQuery, Project
from notesmcp.core.relationships import ItemRelationships, Node
from notesmcp.web.schemas import (
    AgentContextCountsResponse,
    AgentContextResponse,
    BulkResultResponse,
    ItemResponse,
    ProjectResponse,
    RelationChildResponse,
    RelationNodeResponse,
    RelationshipsResponse,
    SkippedItemResponse,
    SourceCardResponse,
    SourceStatusResponse,
    SyncResultResponse,
)


def serialize_project(p: Project) -> ProjectResponse:
    return ProjectResponse(
        id=str(p.id),
        name=p.name,
        parent_id=str(p.parent_id) if p.parent_id is not None else None,
        archived=p.archived,
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


COMPACT_BODY_CHARS = 280


def serialize_item(item: Item, *, compact: bool = False) -> ItemResponse:
    """Wire shape of an item; ``compact`` cuts the body to a short preview for list results."""
    cut = compact and len(item.body) > COMPACT_BODY_CHARS
    return ItemResponse(
        id=str(item.id),
        title=item.title,
        body=item.body[:COMPACT_BODY_CHARS] if cut else item.body,
        body_truncated=cut,
        is_task=item.is_task,
        done=item.done,
        done_at=item.done_at,
        due_at=item.due_at,
        snoozed_until=item.snoozed_until,
        project_id=str(item.project_id) if item.project_id is not None else None,
        tag_ids=sorted(str(t) for t in item.tag_ids),
        created_at=item.created_at,
        updated_at=item.updated_at,
        archived=item.archived,
        source=item.source,
        parent_id=str(item.parent_id) if item.parent_id is not None else None,
    )


def serialize_source_status(s: SourceStatus) -> SourceStatusResponse:
    """Canonical wire shape for SourceStatus.

    Shared by source_status and every <backend>_sync_status endpoint so a new
    SourceStatus field lands on both surfaces at once.
    """
    return SourceStatusResponse(
        name=s.name,
        last_sync_at=s.last_sync_at,
        items_cached=s.items_cached,
        ratelimit_remaining=s.ratelimit_remaining,
        ratelimit_resets_at=s.ratelimit_resets_at,
        last_error=s.last_error,
        next_retry_after=s.next_retry_after,
    )


def serialize_source_card(card: SourceCard) -> SourceCardResponse:
    return SourceCardResponse(
        name=card.name,
        identity=card.identity,
        is_remote=card.is_remote,
        items_total=card.items_total,
        assigned_to_me=card.assigned_to_me,
        last_sync_at=card.last_sync_at,
        last_sync_age_secs=card.last_sync_age_secs,
        health=card.health,
        error=card.error,
    )


def serialize_agent_context(ctx: AgentContext) -> AgentContextResponse:
    return AgentContextResponse(
        generated_at=ctx.generated_at,
        overdue=[serialize_item(i) for i in ctx.overdue],
        due_today=[serialize_item(i) for i in ctx.due_today],
        snoozed_waking_today=[serialize_item(i) for i in ctx.snoozed_waking_today],
        recently_done=[serialize_item(i) for i in ctx.recently_done],
        inbox=[serialize_item(i) for i in ctx.inbox],
        assigned_to_me=[serialize_item(i) for i in ctx.assigned_to_me],
        stale=[serialize_item(i) for i in ctx.stale],
        sources=[serialize_source_card(c) for c in ctx.sources],
        counts=AgentContextCountsResponse(
            overdue=ctx.counts.overdue,
            due_today=ctx.counts.due_today,
            inbox=ctx.counts.inbox,
            assigned_to_me=ctx.counts.assigned_to_me,
            stale=ctx.counts.stale,
            sources_healthy=ctx.counts.sources_healthy,
            sources_amber=ctx.counts.sources_amber,
            sources_red=ctx.counts.sources_red,
            sources_grey=ctx.counts.sources_grey,
            sources_unconfigured=ctx.counts.sources_unconfigured,
        ),
        partial=ctx.partial,
    )


def serialize_bulk_result(result: BulkResult) -> BulkResultResponse:
    return BulkResultResponse(
        matched=result.matched,
        applied=result.applied,
        skipped=result.skipped,
        skipped_items=[
            SkippedItemResponse(item_id=s.item_id, source=s.source, reason=s.reason)
            for s in result.skipped_items
        ],
        duration_ms=result.duration_ms,
    )


def serialize_sync_result(result: SyncResult) -> SyncResultResponse:
    return SyncResultResponse(
        items_upserted=result.items_upserted,
        items_deleted=result.items_deleted,
        duration_ms=result.duration_ms,
        outcome=result.outcome,
        error=result.error,
    )


def item_query_from_request(payload: dict[str, Any]) -> tuple[ItemQuery, str | None]:
    """Build an ItemQuery from the same dict shape ``find_items`` accepts.

    Returns ``(query, source)``. ``source`` is not an ``ItemQuery`` field —
    it's a separate kwarg on the aggregator's find/bulk methods.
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


def serialize_relationships(rels: ItemRelationships) -> RelationshipsResponse:
    """Wire shape for an item's relationships (hierarchy + dependency explanation)."""

    def node(n: Node) -> RelationNodeResponse:
        return RelationNodeResponse(
            id=n.id,
            title=n.title,
            done=n.done,
            source=n.source,
            is_placeholder=n.is_placeholder,
            external_url=n.external_url,
        )

    return RelationshipsResponse(
        item_id=rels.item.id,
        ancestors=[node(n) for n in rels.ancestors],
        children=[
            RelationChildResponse(
                **node(child).model_dump(),
                descendants_done=prog.done,
                descendants_total=prog.total,
            )
            for child, prog in rels.children
        ],
        progress_done=rels.progress.done,
        progress_total=rels.progress.total,
        progress_overdue=rels.progress.overdue,
        waits_on=[node(n) for n in rels.waits_on],
        holds_up=[node(n) for n in rels.holds_up],
        root_blockers=[node(n) for n in rels.root_blockers],
        is_blocked=rels.is_blocked,
    )


__all__ = [
    "item_query_from_request",
    "serialize_agent_context",
    "serialize_bulk_result",
    "serialize_item",
    "serialize_project",
    "serialize_relationships",
    "serialize_source_card",
    "serialize_source_status",
    "serialize_sync_result",
]
