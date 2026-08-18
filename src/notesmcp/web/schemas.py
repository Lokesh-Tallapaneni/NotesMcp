"""Pydantic response models — one per wire shape returned by an API/MCP handler.

Every JSON handler in ``web/routes/*`` declares one of these as its return
type. Veloce serializes ``BaseModel`` returns natively (verified: datetime →
ISO 8601 with offset, StrEnum → value, ``None`` kept, frozenset → list).

Purpose: single source of truth for the wire shape. A dropped or renamed
field in a serializer surfaces at type-check time instead of at runtime as
"the API is missing X". Also gives MCP tool consumers a real response schema
instead of ``object``.

Naming: every model ends in ``Response`` to distinguish from domain
dataclasses (Item / Project / SourceCard) that live in ``notesmcp.core`` and
``notesmcp.aggregator``. Wrapper types (list-envelope, ok-shim) are here too
so handlers never build ad-hoc dicts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, PlainSerializer


def _iso_offset(dt: datetime | None) -> str | None:
    """Emit ``datetime.isoformat()`` — preserves the ``+00:00`` UTC suffix.

    Pydantic's default JSON encoder normalizes UTC to ``Z``, changing the wire
    format the old ``serialize_*(dict)`` helpers produced. Callers depend on
    the ``+HH:MM`` form; every ``datetime`` field on a response model uses this
    serializer via the ``IsoDatetime`` / ``IsoDatetimeOpt`` aliases below.
    """
    return dt.isoformat() if dt is not None else None


IsoDatetime = Annotated[datetime, PlainSerializer(_iso_offset, when_used="json")]
IsoDatetimeOpt = Annotated[datetime | None, PlainSerializer(_iso_offset, when_used="json")]

# ---------------------------------------------------------------------------
# Core domain wire types
# ---------------------------------------------------------------------------


class ItemResponse(BaseModel):
    """Wire shape for a single Item (matches the retired serialize_item dict)."""

    id: str
    title: str
    body: str
    is_task: bool
    done: bool
    done_at: IsoDatetimeOpt
    due_at: IsoDatetimeOpt
    snoozed_until: IsoDatetimeOpt
    project_id: str | None
    tag_ids: list[str]
    created_at: IsoDatetime
    updated_at: IsoDatetime
    archived: bool
    source: str


class ProjectResponse(BaseModel):
    """Wire shape for a single Project."""

    id: str
    name: str
    parent_id: str | None
    archived: bool
    created_at: IsoDatetime
    updated_at: IsoDatetime


class SkippedItemResponse(BaseModel):
    """One item skipped during a bulk_* operation."""

    item_id: str
    source: str
    reason: str


class BulkResultResponse(BaseModel):
    """Outcome of a bulk_snooze / bulk_archive / bulk_tag / bulk_apply call."""

    matched: int
    applied: int
    skipped: int
    skipped_items: list[SkippedItemResponse]
    duration_ms: int


class SourceStatusResponse(BaseModel):
    """Per-source diagnostic snapshot (source_status endpoint + backend_sync_status)."""

    name: str
    last_sync_at: IsoDatetimeOpt
    items_cached: int
    ratelimit_remaining: int | None
    ratelimit_resets_at: IsoDatetimeOpt
    last_error: str | None
    next_retry_after: IsoDatetimeOpt


class SourceCardResponse(BaseModel):
    """One row of the sources dashboard (list_sources / sources tool)."""

    name: str
    identity: str
    is_remote: bool
    items_total: int
    assigned_to_me: int
    last_sync_at: IsoDatetimeOpt
    last_sync_age_secs: int | None
    health: str
    error: str | None


class SyncResultResponse(BaseModel):
    """Outcome of a single sync_source call."""

    items_upserted: int
    items_deleted: int
    duration_ms: int
    outcome: str
    error: str | None


class HealthCheckResponse(BaseModel):
    """Live health-check result for one source."""

    healthy: bool
    latency_ms: int
    exc_class: str | None


# ---------------------------------------------------------------------------
# Agent context (agent_context tool — the big briefing payload)
# ---------------------------------------------------------------------------


class AgentContextCountsResponse(BaseModel):
    overdue: int
    due_today: int
    inbox: int
    assigned_to_me: int
    stale: int
    sources_healthy: int
    sources_amber: int
    sources_red: int
    sources_grey: int


class AgentContextResponse(BaseModel):
    """One-shot LLM briefing across every triage bucket + source health."""

    generated_at: str
    overdue: list[ItemResponse]
    due_today: list[ItemResponse]
    snoozed_waking_today: list[ItemResponse]
    recently_done: list[ItemResponse]
    inbox: list[ItemResponse]
    assigned_to_me: list[ItemResponse]
    stale: list[ItemResponse]
    sources: list[SourceCardResponse]
    counts: AgentContextCountsResponse
    partial: bool


# ---------------------------------------------------------------------------
# Query buckets (today / review / recent-activity / search)
# ---------------------------------------------------------------------------


class BucketTruncationFlags(BaseModel):
    """Per-bucket ``truncated`` flags for today / review responses."""

    model_config = ConfigDict(extra="allow")


# Callers use `total` to render "showing 100 of 847" and `next_offset` to
# fetch the next page without recomputing `offset + len(items)` themselves.
# Both are optional: `None` means the handler couldn't populate it cheaply
# (e.g. a COUNT(*) would need an extra query, or the operation is
# consumption-based like agent_drain rather than paginated). Handlers that
# already load the full result set to slice a window populate them for free.


class TodayResponse(BaseModel):
    overdue: list[ItemResponse]
    due_today: list[ItemResponse]
    snoozed_waking_today: list[ItemResponse]
    recently_done: list[ItemResponse]
    truncated: dict[str, bool]
    totals: dict[str, int] | None = None


class ReviewResponse(BaseModel):
    created: list[ItemResponse]
    completed: list[ItemResponse]
    still_open: list[ItemResponse]
    stale: list[ItemResponse]
    truncated: dict[str, bool]
    totals: dict[str, int] | None = None


class ActivityEventResponse(BaseModel):
    kind: str
    item_id: str
    title: str
    occurred_at: str


class RecentActivityResponse(BaseModel):
    events: list[ActivityEventResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None


class ItemWithSnippetResponse(ItemResponse):
    """Search hit — an item plus a highlighted excerpt."""

    snippet: str


class SearchResponse(BaseModel):
    items: list[ItemWithSnippetResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None


# ---------------------------------------------------------------------------
# List envelopes
# ---------------------------------------------------------------------------


class ItemsListResponse(BaseModel):
    items: list[ItemResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None


class ProjectsListResponse(BaseModel):
    projects: list[ProjectResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None


class SourcesListResponse(BaseModel):
    sources: list[SourceCardResponse]


class TagCountResponse(BaseModel):
    name: str
    item_count: int


class TagsListResponse(BaseModel):
    tags: list[TagCountResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None


# ---------------------------------------------------------------------------
# Items — expanded views and cross-links
# ---------------------------------------------------------------------------


class ItemDetailResponse(BaseModel):
    """GET /api/items/{id} — item plus project name, tag names, dependency edges."""

    item: ItemResponse
    project_name: str | None
    tag_names: list[str]
    blockers: list[str]
    blocked_by: list[str]
    id: str
    title: str


class LinkedItemResponse(BaseModel):
    """One row inside outgoing/incoming of the links listing."""

    item_id: str
    link_type: str
    created_at: str
    item_title: str
    item_source: str

    model_config = ConfigDict(extra="allow")


class LinksListResponse(BaseModel):
    outgoing: list[LinkedItemResponse]
    incoming: list[LinkedItemResponse]
    truncated: dict[str, bool]
    totals: dict[str, int] | None = None
    next_offsets: dict[str, int] | None = None


# ---------------------------------------------------------------------------
# Sync (aggregator-side)
# ---------------------------------------------------------------------------


class SyncResultsMapResponse(BaseModel):
    """{results: {source_name: SyncResultResponse}} — sync_all / sync tool."""

    results: dict[str, SyncResultResponse]


class BackendSyncResponse(BaseModel):
    """Per-backend synchronous sync (backends.py routes).

    Aggregator deployments return the full counts; single-backend deployments
    (ItemService) return the minimal ``ok`` / ``duration_ms`` pair. The
    optional fields default to None to accommodate both shapes.
    """

    ok: bool
    duration_ms: int
    items_upserted: int | None = None
    items_deleted: int | None = None
    outcome: str | None = None
    error: str | None = None


# ---------------------------------------------------------------------------
# Backend + dashboard status
# ---------------------------------------------------------------------------


class BackendStatusResponse(BaseModel):
    """Header-icon feed on every page (/api/backend/status)."""

    state: str
    label: str
    detail: str
    last_sync_age: str | None


# ---------------------------------------------------------------------------
# Agent messaging
# ---------------------------------------------------------------------------


class AgentPeerResponse(BaseModel):
    prefix: str
    display_name: str


class AgentResponse(BaseModel):
    prefix: str
    display_name: str
    registered_at: str
    last_seen_at: str


class AgentMessageResponse(BaseModel):
    id: str
    from_prefix: str
    to_prefix: str
    reply_to: str | None
    body: str
    created_at: str
    acked_at: str | None


class AgentRegisterResponse(AgentResponse):
    """agent_register returns the caller's Agent plus peer summary + welcome."""

    peers: list[AgentPeerResponse]
    welcome: str


class AgentRecvResponse(BaseModel):
    messages: list[AgentMessageResponse]
    next_cursor: str | None


class AgentDrainResponse(BaseModel):
    messages: list[AgentMessageResponse]
    truncated: bool


class AgentListResponse(BaseModel):
    you: str
    agents: list[AgentResponse]
    peers: list[AgentResponse]


class AgentMessagesHistoryResponse(BaseModel):
    messages: list[AgentMessageResponse]
    next_cursor: str | None


# ---------------------------------------------------------------------------
# Small utility responses
# ---------------------------------------------------------------------------


class OkResponse(BaseModel):
    """``{ok: True}`` — the standard no-body-needed success reply."""

    ok: bool = True


class ErrorResponse(BaseModel):
    """Wire shape for a route-level error branch.

    Matches the ``{code, message}`` dicts our JSONResponse error branches
    emit today (webhook_too_large, azure_unconfigured, not_remote, etc.).
    ``extra="allow"`` accommodates the optional fields those branches
    tack on when the caller can act on them (``limit`` on 413,
    ``max`` on the SSE cap 503, ``hint`` on webhook-secret-required).
    """

    code: str
    message: str

    model_config = ConfigDict(extra="allow")


class OkDetailResponse(BaseModel):
    """``{ok: True, detail: ...}`` — success reply carrying a short message."""

    ok: bool = True
    detail: str


class LinkOkResponse(BaseModel):
    """link_items success payload."""

    ok: bool
    from_item_id: str
    to_item_id: str
    link_type: str


class UnlinkResponse(BaseModel):
    """unlink_items success payload — ``removed=False`` means the edge was absent."""

    ok: bool
    removed: bool


class BackendInfoResponse(BaseModel):
    """Minimum shape for /api/backend-info; adapters may return additional fields.

    ``model_config = ConfigDict(extra="allow")`` lets per-adapter identity
    fields (github: repo/owner; azure: org/project; blob: store/path; etc.)
    ride through without forcing every adapter to update the schema.
    """

    backend: str

    model_config = ConfigDict(extra="allow")


__all__ = [
    "ActivityEventResponse",
    "AgentContextCountsResponse",
    "AgentContextResponse",
    "AgentDrainResponse",
    "AgentListResponse",
    "AgentMessageResponse",
    "AgentMessagesHistoryResponse",
    "AgentPeerResponse",
    "AgentRecvResponse",
    "AgentRegisterResponse",
    "AgentResponse",
    "BackendInfoResponse",
    "BackendStatusResponse",
    "BackendSyncResponse",
    "BucketTruncationFlags",
    "BulkResultResponse",
    "ErrorResponse",
    "HealthCheckResponse",
    "ItemDetailResponse",
    "ItemResponse",
    "ItemWithSnippetResponse",
    "ItemsListResponse",
    "LinkOkResponse",
    "LinkedItemResponse",
    "LinksListResponse",
    "OkDetailResponse",
    "OkResponse",
    "ProjectResponse",
    "ProjectsListResponse",
    "RecentActivityResponse",
    "ReviewResponse",
    "SearchResponse",
    "SkippedItemResponse",
    "SourceCardResponse",
    "SourceStatusResponse",
    "SourcesListResponse",
    "SyncResultResponse",
    "SyncResultsMapResponse",
    "TagCountResponse",
    "TagsListResponse",
    "TodayResponse",
    "UnlinkResponse",
]
