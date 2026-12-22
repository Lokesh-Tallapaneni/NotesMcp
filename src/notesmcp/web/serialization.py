"""Domain-object → pydantic response-model converters.

One helper per canonical wire shape (Item, Project, SourceCard, SourceStatus,
SyncResult, BulkResult, AgentContext). Handlers call these and return the
model; Veloce handles JSON serialization. Single source of truth for the
wire representation so a dataclass field change surfaces here (typed) rather
than as an "API is missing X" bug.

Query payloads are parsed by ``ItemQueryRequest.to_domain()`` in ``web/schemas/queries.py``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime

from notesmcp.aggregator import AggregatorService, BulkResult
from notesmcp.aggregator.source_card import SourceCard
from notesmcp.aggregator.sync import SourceStatus
from notesmcp.core.models import Item, Project
from notesmcp.core.relationships import ItemRelationships, Node
from notesmcp.providers.contract import SyncResult
from notesmcp.services.agent_chat_views import ChatSummary
from notesmcp.services.agent_context import AgentContext
from notesmcp.services.catalog import source_display
from notesmcp.services.item_queries import ItemRows
from notesmcp.services.items import Planning
from notesmcp.web.schemas import (
    AgentChatResponse,
    AgentContextCountsResponse,
    AgentContextResponse,
    BulkItemError,
    BulkItemResultResponse,
    BulkResultResponse,
    ItemResponse,
    ItemsListResponse,
    ProjectResponse,
    RelationChildResponse,
    RelationNodeResponse,
    RelationshipsResponse,
    RemoteHitResponse,
    SearchedSourceResponse,
    SourceCardResponse,
    SourceStatusResponse,
    SyncResultResponse,
    TaskStatusResponse,
)


def serialize_chat_summary(summary: ChatSummary) -> AgentChatResponse:
    """One agent chat as a list row and as the answer of a chat write."""
    return AgentChatResponse.model_validate(asdict(summary))


def serialize_project(p: Project, target_at: str | None) -> ProjectResponse:
    return ProjectResponse(
        id=str(p.id),
        name=p.name,
        parent_id=str(p.parent_id) if p.parent_id is not None else None,
        archived=p.archived,
        target_at=target_at,
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


COMPACT_BODY_CHARS = 280


def serialize_item(
    item: Item,
    *,
    compact: bool = False,
    tag_names: Sequence[str] | None = None,
    pinned_at: str | None = None,
    planning: Planning | None = None,
) -> ItemResponse:
    """Wire shape of an item; ``compact`` cuts the body to a short preview for list results.

    ``tag_names`` are this item's tag names; when given, the response carries them (sorted), so a
    list does not need a second call to show an item's tags. ``pinned`` and ``pinned_at`` come
    from one lookup per response (``services.pins.pinned_among``), not from the item.
    """
    cut = compact and len(item.body) > COMPACT_BODY_CHARS
    planned = planning or Planning(priority=None, repeat=None, plan=None)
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
        archived_at=item.archived_at,
        number=item.number,
        ref=item.ref,
        source=item.source,
        parent_id=str(item.parent_id) if item.parent_id is not None else None,
        assignee=item.assignee,
        assignee_id=item.assignee_id,
        pinned=pinned_at is not None,
        pinned_at=pinned_at,
        tag_names=sorted(tag_names) if tag_names is not None else None,
        priority=planned["priority"],
        repeat=planned["repeat"]["rule"] if planned["repeat"] else None,
        plan=str(planned["plan"]["day"]) if planned["plan"] else None,
        plan_evening=bool(planned["plan"] and planned["plan"]["evening"]),
    )


async def serialize_rows(
    svc: AggregatorService, items: Sequence[Item], compact: bool = False
) -> list[ItemResponse]:
    """Item rows with their tag names and pins, read once for the whole list."""
    from notesmcp.services.items import planning_among
    from notesmcp.services.pins import pinned_among, tag_names_among

    ids = [str(i.id) for i in items]
    names = await tag_names_among(svc, ids)
    pinned = await pinned_among(svc, ids)
    planning = await planning_among(svc, ids)
    return [
        serialize_item(
            i,
            compact=compact,
            tag_names=names.get(str(i.id), []),
            pinned_at=pinned.get(str(i.id)),
            planning=planning.get(str(i.id)),
        )
        for i in items
    ]


async def serialize_buckets(
    svc: AggregatorService, buckets: Mapping[str, Sequence[Item]], compact: bool = False
) -> dict[str, list[ItemResponse]]:
    """Several named item lists with their tag names and pins, read once for all of them."""
    flat = [item for bucket in buckets.values() for item in bucket]
    rows = await serialize_rows(svc, flat, compact) if flat else []
    out: dict[str, list[ItemResponse]] = {}
    start = 0
    for name, bucket in buckets.items():
        out[name] = rows[start : start + len(bucket)]
        start += len(bucket)
    return out


async def serialize_item_rows(
    svc: AggregatorService, rows: ItemRows, compact: bool = False
) -> ItemsListResponse:
    """The ``find_items`` response for every way of reading: one row shape for all of them."""
    responses = await serialize_rows(svc, rows.items, compact)
    if rows.snippets is not None:
        responses = [r.model_copy(update={"snippet": rows.snippets.get(r.id)}) for r in responses]
    searched = rows.searched_sources
    return ItemsListResponse(
        items=responses,
        next_cursor=rows.next_cursor,
        limit=rows.limit,
        total=rows.total,
        statuses=None
        if rows.statuses is None
        else {k: TaskStatusResponse.model_validate(v) for k, v in rows.statuses.items()},
        made_by=rows.made_by,
        searched_sources=None
        if searched is None
        else [SearchedSourceResponse(**asdict(s)) for s in searched],
        remote_hits=None
        if rows.remote_hits is None
        else [RemoteHitResponse(**asdict(h)) for h in rows.remote_hits],
        remote_status=rows.remote_status,
        did_you_mean=rows.did_you_mean,
        did_you_mean_count=rows.did_you_mean_count,
        hidden_matches=rows.hidden_matches,
    )


def serialize_source_status(status: SourceStatus) -> SourceStatusResponse:
    """Canonical wire shape for one source's status: its sync state and item count."""
    s = status.state
    return SourceStatusResponse(
        name=s.name,
        last_sync_at=s.last_sync_at,
        items_total=status.items_total,
        ratelimit_remaining=s.ratelimit_remaining,
        ratelimit_resets_at=s.ratelimit_resets_at,
        error=s.last_error,
        next_retry_after=s.next_retry_after,
        warnings=list(s.warnings),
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
        state=card.state,
        error=card.error,
        warnings=list(card.warnings),
        ratelimit_remaining=card.ratelimit_remaining,
        ratelimit_resets_at=card.ratelimit_resets_at,
        next_retry_after=card.next_retry_after,
        **source_display(card.name),
    )


async def serialize_agent_context(
    svc: AggregatorService, ctx: AgentContext, *, compact: bool = False
) -> AgentContextResponse:
    rows = await serialize_buckets(
        svc,
        {
            "overdue": ctx.overdue,
            "due_today": ctx.due_today,
            "planned_today": ctx.planned_today,
            "snoozed_waking_today": ctx.snoozed_waking_today,
            "recently_done": ctx.recently_done,
            "inbox": ctx.inbox,
            "assigned_to_me": ctx.assigned_to_me,
            "stale": ctx.stale,
        },
        compact,
    )
    return AgentContextResponse(
        generated_at=ctx.generated_at,
        **rows,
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
        truncated=ctx.truncated,
        totals=ctx.totals,
        next_cursor=ctx.next_cursor,
        partial=ctx.partial,
        limits=None if ctx.limits is None else dict(ctx.limits),
    )


def serialize_bulk_result(result: BulkResult) -> BulkResultResponse:
    return BulkResultResponse(
        matched=result.matched,
        applied=result.applied,
        skipped=result.skipped,
        duration_ms=result.duration_ms,
        results=[
            BulkItemResultResponse(
                id=r.item_id,
                source=r.source,
                ok=r.ok,
                error=BulkItemError(code=r.error, message=r.message or r.error, details=r.details)
                if r.error is not None
                else None,
                previous=r.previous,
                next_due=r.next_due,
            )
            for r in result.results
        ],
    )


def serialize_sync_result(result: SyncResult) -> SyncResultResponse:
    return SyncResultResponse(
        items_upserted=result.items_upserted,
        items_deleted=result.items_deleted,
        duration_ms=result.duration_ms,
        outcome=result.outcome,
        error=result.error,
    )


def serialize_relationships(rels: ItemRelationships, *, now: datetime) -> RelationshipsResponse:
    """Wire shape for an item's relationships (hierarchy + dependency explanation).

    ``now`` is ``LocalDay.now()``: a node is overdue once its due day is before today there.
    """

    def status(n: Node) -> str:
        if n.is_placeholder:
            return "placeholder"
        if n.done:
            return "done"
        due = n.due_at
        if due is not None:
            aware = due if due.tzinfo else due.replace(tzinfo=UTC)
            if aware.astimezone(now.tzinfo).date() < now.date():
                return "overdue"
        return "open"

    def node(n: Node) -> RelationNodeResponse:
        return RelationNodeResponse(
            id=n.id,
            title=n.title,
            done=n.done,
            status=status(n),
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
    "serialize_agent_context",
    "serialize_buckets",
    "serialize_bulk_result",
    "serialize_item",
    "serialize_item_rows",
    "serialize_project",
    "serialize_relationships",
    "serialize_rows",
    "serialize_source_card",
    "serialize_source_status",
    "serialize_sync_result",
]
