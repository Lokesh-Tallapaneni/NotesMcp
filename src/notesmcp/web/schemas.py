"""Pydantic request + response models — one per wire shape across the HTTP/MCP boundary.

Response models: every JSON handler in ``web/api/*`` declares one as its
return type. Veloce serializes ``BaseModel`` returns natively (verified:
datetime → ISO 8601 with offset, StrEnum → value, ``None`` kept, frozenset
→ list).

Request models: handlers that used to accept ``dict[str, Any]`` or an
``action: str`` dispatched via runtime if/elif migrate to a typed model
here. Wins: Swagger shows real field names, bad ``action`` values 422 at
validation instead of raising from a handler branch, one model parse
instead of N ``Body(embed=True)`` fields.

Purpose: single source of truth for the wire shape in both directions. A
dropped or renamed field surfaces at type-check time instead of runtime.

Naming: response models end in ``Response``; request models end in
``Request``. Wrapper types (list-envelope, ok-shim) stay here so handlers
never build ad-hoc dicts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, cast

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, RootModel

from notesmcp.core.clock import LocalDay
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import TagId, as_project_id
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, ItemQuery, Order, OrderBy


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
    parent_id: str | None = None
    # True when a compact listing cut the body down to a preview.
    body_truncated: bool = False
    # Tag names, sorted. Present on list and search results; null where only tag_ids are given.
    tag_names: list[str] | None = None
    # Local items: free text; synced items: the source's assignee name; null when unassigned.
    assignee: str | None = None
    # Pinned to the top of the Notes list; filled on item reads and writes, false elsewhere.
    pinned: bool = False
    # When it was pinned (newest pin first in the Pinned group); left out when not pinned.
    pinned_at: str | None = Field(default=None, exclude_if=lambda value: value is None)
    # Set by writes only (an empty list when nothing was skipped); left out of every list row.
    warnings: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)
    # Set by a text search only: the excerpt around the match, [term] marking it.
    snippet: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ProjectResponse(BaseModel):
    """Wire shape for a single Project."""

    id: str
    name: str
    parent_id: str | None
    archived: bool
    created_at: IsoDatetime
    updated_at: IsoDatetime


class ProjectTargetResponse(BaseModel):
    """A project's stored target date (ISO), or null once cleared."""

    target_at: str | None


class ProjectRestoreResponse(ProjectResponse):
    """A restored project; ``moved_to_root`` is true when its parent was archived or gone."""

    moved_to_root: bool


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
    applied_ids: list[str] = []


class SourceStatusResponse(BaseModel):
    """Per-source diagnostic snapshot (source_status endpoint + backend_sync_status)."""

    name: str
    last_sync_at: IsoDatetimeOpt
    items_total: int
    ratelimit_remaining: int | None
    ratelimit_resets_at: IsoDatetimeOpt
    error: str | None
    next_retry_after: IsoDatetimeOpt
    warnings: list[str] = []


class AdapterSyncStatusResponse(BaseModel):
    """Single-backend (non-aggregator) sync-status shape.

    Every adapter's ``sync_status()`` returns at minimum a ``backend`` tag
    and a base skeleton (``last_sync_at`` + a small count of cached rows).
    Adapter-specific identity and rate-limit fields (github ``owner``/
    ``repo``/``ratelimit_remaining``, azure ``org``/``project``, notion
    ``database_id``, etc.) ride through via ``extra="allow"`` so per-
    backend detail reaches the caller without an adapter-specific
    response model on every route.
    """

    backend: str
    last_sync_at: str | None = None

    model_config = ConfigDict(extra="allow")


class SourceCardResponse(BaseModel):
    """One row of the sources dashboard (list_sources / sources tool)."""

    name: str
    identity: str
    is_remote: bool
    items_total: int
    assigned_to_me: int
    last_sync_at: IsoDatetimeOpt
    last_sync_age_secs: int | None
    state: str  # ok | stale | failing | never_synced | not_configured
    error: str | None
    warnings: list[str] = []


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
    warnings: list[str] = []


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
    sources_unconfigured: int = 0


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
    planned_today: list[ItemResponse] = []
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
    item_title: str
    at: str
    actor: str | None = None


class RecentActivityResponse(BaseModel):
    events: list[ActivityEventResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None


class SearchedSourceResponse(BaseModel):
    """One source covered by a search, so callers know what the results could not include."""

    name: str
    state: str  # ok | stale | failing
    last_sync_age_secs: int | None


class RemoteHitResponse(BaseModel):
    """A provider search result that was never synced; import it to work with it here."""

    source: str
    external_id: str
    title: str
    url: str | None = None
    state: str | None = None
    synced: bool = False


# ---------------------------------------------------------------------------
# List envelopes
# ---------------------------------------------------------------------------


class TagManageResponse(BaseModel):
    action: str
    name: str
    new_name: str | None = None
    # False when nothing changed (a rename that only changes case: names are stored lowercase).
    changed: bool = True


class AgentWhoamiResponse(BaseModel):
    prefix: str
    display_name: str | None
    registered: bool
    scope: str
    kind: str


class AgentBroadcastResponse(BaseModel):
    sent_to: list[str]
    skipped: dict[str, str]


class HealthResponse(BaseModel):
    """One-call health: database, per-source state, key counts."""

    status: str
    database: str
    sources: dict[str, str]
    not_configured: list[str]
    # How long a create's idempotency key is remembered; clients may resend within this window.
    idempotency_ttl_days: int | None = None
    # Stable random id of this server; unchanged by restarts, upgrades and a new address.
    instance_id: str | None = None


class SummaryRowResponse(BaseModel):
    group: list[str]
    count: int
    open: int
    done: int
    overdue: int
    waiting: int


class SummaryResponse(BaseModel):
    """Group-by summary: one row per combination of the requested dimensions."""

    group_by: list[str]
    rows: list[SummaryRowResponse]


class CommentResponse(BaseModel):
    author: str
    body: str
    created_at: str


class CommentsResponse(BaseModel):
    item_id: str
    source: str
    comments: list[CommentResponse]


class ItemChangeResponse(BaseModel):
    """One entry of an item's change log."""

    op: str
    actor: str
    at: str
    request_id: str | None = None
    change_id: int | None = None
    # Review outcome of an agent's change: pending, accepted, reverted or dismissed; None when
    # the change is not reviewed (a person's edit, a refusal, a change with no diff).
    review: str | None = None
    diff: dict[str, Any] | None = None
    # From the key's kind when the change was made: agent keys true, people and the dashboard false.
    is_agent: bool = False
    # "person", "agent" or "system" (the server itself); `actor` is the key's label.
    actor_kind: str = "person"


class ItemHistoryResponse(BaseModel):
    item_id: str
    changes: list[ItemChangeResponse]


class StatsResponse(BaseModel):
    """Workspace counts for planning: by source/project and created/done per day."""

    total: int
    by_source: dict[str, dict[str, int]]
    by_project: dict[str, dict[str, int]]
    created_per_day: dict[str, int]
    done_per_day: dict[str, int]
    done_unreviewed: int = 0


class ItemsListResponse(BaseModel):
    items: list[ItemResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None
    # Keyset paging: pass next_cursor back as `cursor`; truncated is exact (no guessing at limit).
    next_cursor: str | None = None
    # With with_status=true: status, days_overdue, waiting_on per task id (as tasks/statuses).
    statuses: dict[str, dict[str, Any]] | None = None
    # A text search (find_items text=) adds the facts below; a plain listing leaves them out.
    searched_sources: list[SearchedSourceResponse] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Live provider results when the local index had nothing (see the `remote` parameter).
    remote_hits: list[RemoteHitResponse] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    remote_status: dict[str, str] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # When nothing matched: a close spelling that does match, and how many results it has.
    did_you_mean: str | None = Field(default=None, exclude_if=lambda value: value is None)
    did_you_mean_count: int | None = Field(default=None, exclude_if=lambda value: value is None)


class ProjectsListResponse(BaseModel):
    projects: list[ProjectResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None


class SourcesListResponse(BaseModel):
    sources: list[SourceCardResponse]


class TagCountResponse(BaseModel):
    id: str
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


class RelationNodeResponse(BaseModel):
    """An item referenced from a relationship (parent, child, blocker, ...)."""

    id: str
    title: str
    done: bool
    source: str
    is_placeholder: bool = False
    external_url: str | None = None
    status: str = "open"


class RelationChildResponse(RelationNodeResponse):
    """A child plus its own roll-up so the parent can show per-child progress."""

    descendants_done: int = 0
    descendants_total: int = 0


class RelationshipsResponse(BaseModel):
    """Where an item sits: hierarchy, roll-up progress and dependency explanation."""

    item_id: str
    ancestors: list[RelationNodeResponse]
    children: list[RelationChildResponse]
    progress_done: int
    progress_total: int
    progress_overdue: int
    waits_on: list[RelationNodeResponse]
    holds_up: list[RelationNodeResponse]
    root_blockers: list[RelationNodeResponse]
    is_blocked: bool


class LastChangeResponse(BaseModel):
    """Who last changed an item, how, and when (from the change log)."""

    actor: str
    actor_kind: str = "person"
    op: str
    at: str


class ItemDetailResponse(BaseModel):
    """GET /api/v1/items/{id} — item plus project name, tag names, dependency edges."""

    item: ItemResponse
    project_name: str | None
    tag_names: list[str]
    blockers: list[str]
    blocked_by: list[str]
    relationships: RelationshipsResponse | None = None
    last_changed: LastChangeResponse | None = None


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


class WireModel(BaseModel):
    """Base of the typed answers: an unknown field is an error, never silently dropped."""

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Tasks page
# ---------------------------------------------------------------------------


class TaskRowResponse(WireModel):
    """One task as the Tasks, Today and project pages list it."""

    id: str
    title: str
    status: str
    days_overdue: int
    due_at: str | None
    done: bool
    assigned_to_me: bool
    project_id: str | None
    project_name: str | None
    source: str
    ref: str | None
    waiting_on: int
    holds_up: int
    tag_names: list[str]
    priority: str | None
    assignee: str | None
    updated_at: str


class TabCountsResponse(WireModel):
    """Open tasks per Tasks tab, counted over every row (not only the page)."""

    all: int
    overdue: int
    today: int
    waiting: int
    nodue: int


class TasksViewResponse(WireModel):
    tasks: list[TaskRowResponse]
    # Rows on this page per status word, plus all, no_due and due_today.
    counts: dict[str, int]
    tab_counts: TabCountsResponse
    done_total: int
    total: int
    next_offset: int | None
    truncated: bool
    now: str


class NextDueResponse(WireModel):
    id: str
    title: str
    due_at: str


class ProjectTaskFiguresResponse(WireModel):
    """Open-task figures for one project."""

    open: int
    overdue: int
    waiting: int
    dated: int
    next_due: NextDueResponse | None
    source: str


class TasksByProjectResponse(WireModel):
    open_tasks: int
    projects: dict[str, ProjectTaskFiguresResponse]


class TaskStatusResponse(WireModel):
    """A task's status word, whole days overdue and open blockers."""

    status: str
    days_overdue: int
    waiting_on: int


class TaskStatusesResponse(RootModel[dict[str, TaskStatusResponse]]):
    """Task id to its status entry; notes and unknown ids are left out."""


# ---------------------------------------------------------------------------
# Today page and navigation
# ---------------------------------------------------------------------------


class PlanResponse(WireModel):
    """The day a task is planned for, and whether it is an evening plan."""

    day: str
    evening: bool


class PlannedTaskRowResponse(TaskRowResponse):
    plan: PlanResponse


class HoldingUpResponse(WireModel):
    """One task in the longest chain of tasks waiting on each other."""

    id: str
    title: str
    done: bool


class TodayWeekResponse(WireModel):
    done: int
    done_last_week: int
    done_unreviewed: int
    overdue: int
    open: int


class ProjectTallyResponse(WireModel):
    """Open, overdue, waiting and done task counts for one project name."""

    project: str
    open: int
    overdue: int
    waiting: int
    done: int


class RecentEntryResponse(WireModel):
    kind: str
    item_id: str
    item_title: str
    at: str


class BackFromSnoozeResponse(WireModel):
    id: str
    title: str
    source: str
    done: bool


class PinnedNoteResponse(WireModel):
    id: str
    title: str
    updated_at: str


class TodayViewResponse(WireModel):
    """Everything the Today page renders."""

    date: str
    act_now: list[TaskRowResponse]
    overdue_total: int
    overdue_hidden: int
    planned: list[PlannedTaskRowResponse]
    planned_evening: list[PlannedTaskRowResponse]
    holding_up: list[HoldingUpResponse]
    rest_of_week: list[TaskRowResponse]
    week: TodayWeekResponse
    by_project: list[ProjectTallyResponse]
    created_per_day: dict[str, int]
    done_per_day: dict[str, int]
    recent: list[RecentEntryResponse]
    back_from_snooze: list[BackFromSnoozeResponse]
    pinned_notes: list[PinnedNoteResponse]


class DayEntryResponse(WireModel):
    id: str
    title: str
    due_at: str | None


class SlippedEntryResponse(DayEntryResponse):
    # True when the task was due (not just planned) on or before today.
    deadline: bool


class CloseTheDayResponse(WireModel):
    date: str
    done: list[DayEntryResponse]
    slipped: list[SlippedEntryResponse]
    tomorrow: list[DayEntryResponse]


class NavSourceResponse(WireModel):
    name: str
    state: str
    last_sync_age_secs: int | None
    is_remote: bool


class NavCountsResponse(WireModel):
    """Sidebar badges and the per-source status list."""

    inbox: int
    review: int
    unsorted: int
    tasks: int
    notes: int
    today: int
    sources: list[NavSourceResponse]
    sources_attention: int
    timezone: str
    timezone_source: str


class NavAboutResponse(WireModel):
    """The newest release heading and its bullet lines (empty when there is no note)."""

    release: str
    notes: list[str]


# ---------------------------------------------------------------------------
# Review queue and activity feed
# ---------------------------------------------------------------------------


class ChangeEntryResponse(WireModel):
    """The fields every change-log entry shows, whichever list it appears in."""

    id: int
    item_id: str
    item_title: str | None
    source: str | None
    is_task: bool | None
    op: str
    actor: str | None
    actor_kind: str
    is_agent: bool
    at: str


class ChangePreviewResponse(WireModel):
    """A new item as it looks now: title, project, due date and the start of its notes."""

    title: str
    project_name: str | None
    due_at: str | None
    is_task: bool
    excerpt: str


class InboxChangeResponse(ChangeEntryResponse):
    # Field name to [old, new]; free-form because the fields differ per operation.
    diff: dict[str, Any] | None
    preview: ChangePreviewResponse | None


class InboxChangesResponse(WireModel):
    count: int
    changes: list[InboxChangeResponse]
    # Project and parent ids a diff mentions, to the name to show.
    names: dict[str, str]


class ActivityFeedEventResponse(ChangeEntryResponse):
    item_exists: bool
    diff: dict[str, Any] | None
    review: str | None
    refused: bool
    needed: str | None
    revertable: bool


class ActivityFeedResponse(WireModel):
    truncated: bool
    next_offset: int | None
    names: dict[str, str]
    events: list[ActivityFeedEventResponse]


class AcceptedResponse(WireModel):
    """How many pending changes ``accept-all`` accepted."""

    accepted: int


# ---------------------------------------------------------------------------
# Item page, authors and attachments
# ---------------------------------------------------------------------------


class ItemLinkResponse(WireModel):
    """One link on the item page; the other item's title and source are empty when it is gone."""

    item_id: str
    link_type: str
    created_at: str
    item_title: str | None
    item_source: str | None


class ItemViewLinksResponse(WireModel):
    outgoing: list[ItemLinkResponse]
    incoming: list[ItemLinkResponse]


class RepeatResponse(WireModel):
    """How a task repeats; ``managed_by`` is set when the source (Todoist) owns the repeat."""

    rule: str | None
    label: str
    managed_by: str | None = Field(default=None, exclude_if=lambda value: value is None)


class CreatedByResponse(WireModel):
    """Who created an item: the label, and whether an agent key did."""

    actor: str
    is_agent: bool


class MentionResponse(WireModel):
    """An item that mentions this one by title without linking to it."""

    id: str
    title: str
    is_task: bool


class ItemViewResponse(WireModel):
    """Everything the item page shows: item, rendered body, relationships, links, history."""

    item: ItemResponse
    project_name: str | None
    tag_names: list[str]
    external_url: str
    external_id: str
    source: str
    # The source's own record of the item (free-form, differs per source).
    meta: dict[str, Any]
    last_changed: LastChangeResponse | None
    links: ItemViewLinksResponse
    relationships: RelationshipsResponse
    days_overdue: int
    placeholder: bool
    # name, size, href and from (the source) of each file the source says is attached.
    remote_attachments: list[dict[str, Any]]
    priority: str | None
    repeat: RepeatResponse | None
    plan: PlanResponse | None
    mentioned_in: list[MentionResponse]
    created_by: CreatedByResponse | None
    rendered_body: str
    status: str


class ItemAuthorsResponse(WireModel):
    authors: dict[str, CreatedByResponse]


class AttachmentResponse(WireModel):
    """A file attached to an item, with the URL it is served from."""

    id: str
    item_id: str
    file_name: str
    mime_type: str
    size_bytes: int
    source: str | None
    upstream_url: str | None
    added_by: str | None
    created_at: str
    inline: bool
    url: str


class AttachmentsListResponse(WireModel):
    attachments: list[AttachmentResponse]


# ---------------------------------------------------------------------------
# Projects, agents, saved views, archive and small reads
# ---------------------------------------------------------------------------


def omit_none() -> Any:
    """A field that is left out of the answer when it is None."""
    return Field(default=None, exclude_if=lambda value: value is None)


class ProjectUpdateResponse(WireModel):
    id: str
    project_id: str
    author: str
    body: str
    health: str | None
    created_at: str


class ProjectUpdatesResponse(WireModel):
    updates: list[ProjectUpdateResponse]


class ProjectBriefResponse(WireModel):
    id: str
    name: str
    archived: bool


class ProjectCountsResponse(WireModel):
    done: int
    total: int
    overdue: int
    waiting: int


class BurnupPointResponse(WireModel):
    """Tasks created and tasks finished by the end of one week."""

    at: str
    scope: int
    done: int


class ProjectNoteResponse(WireModel):
    id: str
    title: str
    updated_at: str


class ProjectViewResponse(WireModel):
    """One project's counts, the tasks holding it up, what is due next and its notes."""

    project: ProjectBriefResponse
    counts: ProjectCountsResponse
    target_at: str | None
    days_to_target: int | None
    health: str
    health_reported: bool
    updates: list[ProjectUpdateResponse]
    burnup: list[BurnupPointResponse]
    blocking: list[TaskRowResponse]
    next_due: list[TaskRowResponse]
    tasks: list[TaskRowResponse]
    notes: list[ProjectNoteResponse]


class AgentRuleResponse(WireModel):
    rule: str
    label: str
    enabled: bool


class AgentRulesResponse(WireModel):
    rules: list[AgentRuleResponse]


class KeyLastChangeResponse(WireModel):
    """The most recent change a key made."""

    op: str
    at: str


class ConnectedKeyResponse(WireModel):
    changes_today: int
    changes_week: int
    label: str
    prefix: str
    scope: str
    kind: str
    last_used_at: str | None
    status: str
    expires_at: str | None
    last_change: KeyLastChangeResponse | None


class ConnectedKeysResponse(WireModel):
    """Active API keys with their scope, last use and last change (who is connected)."""

    keys: list[ConnectedKeyResponse]
    live_now: int
    toolset: str
    changes_week: int
    pending_review: int


class SavedViewResponse(WireModel):
    id: str
    name: str
    # The filters and grouping the view restores; the keys belong to the Tasks page.
    state: dict[str, Any]


class SavedViewsResponse(WireModel):
    views: list[SavedViewResponse]


class PurgeResponse(WireModel):
    """Archived items deleted for good, and each one skipped with its reason."""

    deleted: list[str]
    skipped: list[dict[str, str]]


class SyncRulesResponse(WireModel):
    """How background syncing is configured (read-only)."""

    interval_secs: int
    background_sync: bool
    archive_retention_days: int
    env_var: str


class AssigneesResponse(WireModel):
    assignees: list[str]


class DateParseResponse(WireModel):
    """A typed date read in the server's time zone; ``reason`` explains a failure."""

    ok: bool
    reason: str | None = omit_none()
    date: str | None = omit_none()
    iso: str | None = omit_none()
    days_from_today: int | None = omit_none()


# ---------------------------------------------------------------------------
# Graph, tree and command palette
# ---------------------------------------------------------------------------


class GraphNodeResponse(WireModel):
    """A live item with its parent and status (the Tree and Map pages)."""

    id: str
    title: str
    status: str
    due_at: str | None
    days_overdue: int
    source: str
    ref: str | None
    parent_id: str | None
    waiting_on: int
    is_task: bool
    project_id: str | None


class GraphViewResponse(WireModel):
    nodes: list[GraphNodeResponse]
    # Each edge is [blocker id, blocked id].
    blocks: list[list[str]]


class MapNodeResponse(WireModel):
    """An item on a dependency edge, compact."""

    id: str
    title: str
    status: str
    due_at: str | None
    days_overdue: int
    waiting_on: int
    project_id: str | None


class MapViewResponse(WireModel):
    view: str
    nodes: list[MapNodeResponse]
    blocks: list[list[str]]
    total: int


class MapClusterResponse(WireModel):
    """One project's share of the Map, for graphs too big to draw as one board."""

    project_id: str | None
    name: str
    path: str
    nodes: int
    open: int
    blocked: int
    overdue: int


class MapClustersResponse(WireModel):
    view: str
    total: int
    threshold: int
    clusters: list[MapClusterResponse]


class TreeBriefResponse(WireModel):
    id: str
    title: str


class TreeNodeResponse(WireModel):
    id: str
    title: str
    status: str
    is_task: bool
    due_at: str | None
    days_overdue: int
    source: str
    ref: str | None
    children: int
    done_below: int
    total_below: int
    waits_on: list[TreeBriefResponse]
    holds_up: list[TreeBriefResponse]
    waits_on_count: int
    holds_up_count: int


class TreeLevelResponse(WireModel):
    """One level of the parent/child tree, a page at a time."""

    parent_id: str | None
    loose: bool
    total: int
    next_offset: int | None
    loose_total: int | None
    nodes: list[TreeNodeResponse]


class PaletteEntryResponse(WireModel):
    """One line of the command palette."""

    kind: str
    label: str
    sub: str
    href: str
    id: str | None = omit_none()
    action: str | None = omit_none()
    group: str | None = omit_none()


class PaletteResponse(WireModel):
    items: list[PaletteEntryResponse]


# ---------------------------------------------------------------------------
# Records: fixed envelopes; the fields of a record itself belong to the user's record type
# ---------------------------------------------------------------------------


class LooseModel(WireModel):
    """Like WireModel but tolerant of extra keys: record data carries the user's own fields."""

    model_config = ConfigDict(extra="allow")


class NamedRefResponse(WireModel):
    id: str
    name: str


class RecordTypeBriefResponse(LooseModel):
    """A record type in the short form (the project overview adds its mode)."""

    name: str
    purpose: str
    records: int
    points_to: list[str]
    mode: str | None = omit_none()
    violations: int | None = omit_none()


class RecordTypesResponse(WireModel):
    types: list[RecordTypeBriefResponse]


class RecordTypeDetailResponse(LooseModel):
    """One record type with its fields, rules, unique key and summary fields."""

    id: str
    name: str
    purpose: str
    version: int
    mode: str
    key_fields: list[str]
    summary_fields: list[str]
    # Each field: name, kind, required and the rules of its kind.
    fields: list[dict[str, Any]]
    records: int
    violations: int | None = omit_none()


class RecordTypeRowResponse(LooseModel):
    """A stored record type (what define, edit and mode answer).

    It also carries ``schema``, the type's definition (a free-form object; a field of that name
    would shadow a pydantic attribute, so it is not declared).
    """

    id: str
    project_id: str
    name: str
    purpose: str
    summary_fields: list[str]
    key_fields: list[str]
    mode: str
    version: int
    archived: bool
    created_by: str
    created_at: str
    updated_at: str


class RecordOverviewProjectResponse(WireModel):
    id: str
    name: str
    types: list[RecordTypeBriefResponse]


class RecordOverviewResponse(WireModel):
    projects: list[RecordOverviewProjectResponse]


class RecordSearchRowResponse(WireModel):
    id: str
    title: str
    type: str
    project: NamedRefResponse


class RecordSearchResponse(WireModel):
    total: int
    truncated: bool
    rows: list[RecordSearchRowResponse]


class RecordFindResponse(LooseModel):
    """A page of records; each row is the record's id plus the fields asked for."""

    total: int
    truncated: bool
    next_cursor: str | None
    rows: list[dict[str, Any]]
    error: dict[str, Any] | None = omit_none()


class RecordPageTypeResponse(WireModel):
    name: str
    purpose: str
    version: int
    mode: str
    archived: bool
    key_fields: list[str]
    summary_fields: list[str]
    fields: list[dict[str, Any]]


class RecordRefResponse(WireModel):
    id: str
    title: str
    type: str


class RecordPageResponse(LooseModel):
    """One record with its type, resolved references, what points at it, links and violations."""

    id: str
    project: NamedRefResponse
    type: RecordPageTypeResponse
    title: str
    record: dict[str, Any]
    references: dict[str, list[RecordRefResponse]]
    referenced_by: list[dict[str, Any]]
    links: list[dict[str, Any]]
    violations: list[dict[str, Any]]


class RecordWriteResponse(LooseModel):
    record: dict[str, Any]
    created: bool
    violations: list[dict[str, Any]]


class RecordVersionResponse(WireModel):
    version: int
    summary: str
    author: str
    created_at: str


class RecordVersionsResponse(WireModel):
    versions: list[RecordVersionResponse]


class RecordViolationRowResponse(LooseModel):
    id: str
    version: int
    errors: list[dict[str, Any]]
    detected_at: str
    summary: dict[str, Any]


class RecordViolationsResponse(WireModel):
    total: int
    truncated: bool
    next_offset: int | None
    rows: list[RecordViolationRowResponse]


class RecordFailuresResponse(LooseModel):
    """Recent rejected writes with their input; the same mistake is one entry with a count."""

    total: int
    truncated: bool
    entries: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


class EnvOverrideResponse(WireModel):
    """A credential field an environment variable still sets, whatever is saved."""

    field: str
    env_var: str


class SettingsSourceFieldResponse(WireModel):
    key: str
    label: str
    kind: str
    required: bool
    help: str | None
    env_var: str
    # env (set by the environment), saved or unset.
    state: str


class SettingsSourceCardResponse(WireModel):
    name: str
    title: str
    fields: list[SettingsSourceFieldResponse]


class SettingsSourcesResponse(WireModel):
    locked: bool
    sources: list[SettingsSourceCardResponse]


class SaveSourceResponse(WireModel):
    ok: bool
    latency_ms: int | None
    cleared: list[str]
    warnings: list[str]
    env_overrides: list[EnvOverrideResponse]


class DisconnectSourceResponse(WireModel):
    ok: bool
    removed_fields: list[str]
    items_purged: int
    items_kept: int
    configured: bool
    env_overrides: list[EnvOverrideResponse]


class McpSettingsResponse(WireModel):
    """The published tool profile and ready-to-paste client configs (read-only)."""

    toolset: str
    core_tools: int
    http_config: dict[str, Any]
    stdio_config: dict[str, Any]


class ConnectClientResponse(WireModel):
    id: str
    title: str
    where: str


class ConnectClientsResponse(WireModel):
    clients: list[ConnectClientResponse]


class ConnectAiResponse(WireModel):
    """A key made for one AI tool, with the setup text that carries it (shown once)."""

    client: str
    title: str
    where: str
    format: str
    text: str
    key_prefix: str
    note: str


class ConnectPhoneResponse(WireModel):
    """The phone app's link and QR code; empty when a phone cannot reach this server."""

    reachable: bool
    address: str
    link: str | None
    qr_svg: str | None
    other_addresses: list[str]
    key_prefix: str | None
    note: str


class SecuritySettingsResponse(WireModel):
    allowed_origins: list[str]
    allowed_ips: list[str]
    require_master_key_for_dashboard: bool
    trust_proxy_headers: bool


class MyNameResponse(WireModel):
    """The owner's name that "assigned to me" matches on local items (empty when not set)."""

    name: str


class ApiKeyRowResponse(WireModel):
    prefix: str
    label: str
    scope: str
    kind: str
    created_at: str
    last_used_at: str | None
    expires_at: str | None
    revoked_at: str | None
    expired: bool


class ApiKeysResponse(WireModel):
    keys: list[ApiKeyRowResponse]


class MintedKeyResponse(WireModel):
    """A new key; the token is shown once and never stored in clear."""

    prefix: str
    label: str
    token: str
    kind: str


class PasswordStateResponse(WireModel):
    set: bool


class ReloginResponse(WireModel):
    """The change worked and every browser must sign in again."""

    ok: bool
    relogin: bool


class MasterKeyInfoResponse(WireModel):
    source: str
    path: str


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


# ---------------------------------------------------------------------------
# Request models — one BaseModel per handler that used to accept dict[str, Any]
# or dispatch on a string ``action`` param. Validation lives here so bad input
# 422s at request parse time, not from a handler branch after auth + guard.
# ---------------------------------------------------------------------------


class ItemQueryRequest(BaseModel):
    """Wire shape mirroring the ``ItemQuery`` domain dataclass.

    ``source`` isn't an ItemQuery field — it rides here so bulk handlers can
    pull it out separately (same shape the retired ``item_query_from_request``
    dict parser carried). Order + order_by are validated inside ``to_domain``
    against the domain's allowed literals so a bad value raises a
    ``ValidationError`` with the same message the ``find_items`` GET route
    produces.

    Unknown fields are refused: a misspelt filter (``tag`` for ``tag_ids``) would otherwise be
    dropped and the bulk action would run on every item.
    """

    model_config = ConfigDict(extra="forbid")

    project_id: str | None = None
    tag_ids: list[str] = []
    is_task: bool | None = None
    done: bool | None = None
    due_before: str | None = None
    due_after: str | None = None
    include_snoozed: bool = False
    include_archived: bool = False
    ready_only: bool = False
    limit: int = 100
    offset: int = 0
    order_by: str = "updated"
    order: str = "desc"
    source: str | None = None

    def to_domain(self, day: LocalDay) -> tuple[ItemQuery, str | None]:
        """Build an ``ItemQuery`` + optional source name; dates are read in ``day``'s zone."""
        if self.order_by not in ORDER_BY_COLUMN:
            raise ValidationError(
                field="order_by",
                reason=f"must be one of {sorted(ORDER_BY_COLUMN)}; got {self.order_by!r}",
            )
        if self.order not in ORDER_DIRECTION:
            raise ValidationError(
                field="order",
                reason=f"must be one of {sorted(ORDER_DIRECTION)}; got {self.order!r}",
            )
        query = ItemQuery(
            project_id=as_project_id(self.project_id),
            tag_ids=frozenset(TagId(t) for t in self.tag_ids),
            is_task=self.is_task,
            done=self.done,
            due_before=parse_when(self.due_before, day=day, field="due_before")
            if self.due_before
            else None,
            due_after=parse_when(self.due_after, day=day, field="due_after")
            if self.due_after
            else None,
            include_snoozed=self.include_snoozed,
            include_archived=self.include_archived,
            ready_only=self.ready_only,
            limit=self.limit,
            offset=self.offset,
            order_by=cast(OrderBy, self.order_by),
            order=cast(Order, self.order),
        )
        return query, self.source


# The MCP-visible action-dispatched handlers (bulk_apply, manage_project,
# manage_dependency, manage_label) stay on individual `Body(embed=True)`
# params — the MCP wire format is flat top-level arguments, and a single
# BaseModel body would force callers to nest under `body: {...}`. Their
# `action` params are typed as ``Literal[…]`` directly on the handler
# signature so a bad value 422s at request validation, no wire-shape
# change needed.


__all__ = [
    "AcceptedResponse",
    "ActivityEventResponse",
    "ActivityFeedEventResponse",
    "ActivityFeedResponse",
    "AdapterSyncStatusResponse",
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
    "AgentRuleResponse",
    "AgentRulesResponse",
    "ApiKeyRowResponse",
    "ApiKeysResponse",
    "AssigneesResponse",
    "AttachmentResponse",
    "AttachmentsListResponse",
    "BackFromSnoozeResponse",
    "BackendSyncResponse",
    "BulkResultResponse",
    "BurnupPointResponse",
    "ChangeEntryResponse",
    "ChangePreviewResponse",
    "CloseTheDayResponse",
    "ConnectAiResponse",
    "ConnectClientResponse",
    "ConnectClientsResponse",
    "ConnectPhoneResponse",
    "ConnectedKeyResponse",
    "ConnectedKeysResponse",
    "CreatedByResponse",
    "DateParseResponse",
    "DayEntryResponse",
    "DisconnectSourceResponse",
    "EnvOverrideResponse",
    "ErrorResponse",
    "GraphNodeResponse",
    "GraphViewResponse",
    "HealthCheckResponse",
    "HoldingUpResponse",
    "InboxChangeResponse",
    "InboxChangesResponse",
    "ItemAuthorsResponse",
    "ItemDetailResponse",
    "ItemLinkResponse",
    "ItemQueryRequest",
    "ItemResponse",
    "ItemViewLinksResponse",
    "ItemViewResponse",
    "ItemsListResponse",
    "KeyLastChangeResponse",
    "LinkOkResponse",
    "LinkedItemResponse",
    "LinksListResponse",
    "LooseModel",
    "MapClusterResponse",
    "MapClustersResponse",
    "MapNodeResponse",
    "MapViewResponse",
    "MasterKeyInfoResponse",
    "McpSettingsResponse",
    "MentionResponse",
    "MintedKeyResponse",
    "MyNameResponse",
    "NamedRefResponse",
    "NavAboutResponse",
    "NavCountsResponse",
    "NavSourceResponse",
    "NextDueResponse",
    "OkDetailResponse",
    "OkResponse",
    "PaletteEntryResponse",
    "PaletteResponse",
    "PasswordStateResponse",
    "PinnedNoteResponse",
    "PlanResponse",
    "PlannedTaskRowResponse",
    "ProjectBriefResponse",
    "ProjectCountsResponse",
    "ProjectNoteResponse",
    "ProjectResponse",
    "ProjectTallyResponse",
    "ProjectTaskFiguresResponse",
    "ProjectUpdateResponse",
    "ProjectUpdatesResponse",
    "ProjectViewResponse",
    "ProjectsListResponse",
    "PurgeResponse",
    "RecentActivityResponse",
    "RecentEntryResponse",
    "RecordFailuresResponse",
    "RecordFindResponse",
    "RecordOverviewProjectResponse",
    "RecordOverviewResponse",
    "RecordPageResponse",
    "RecordPageTypeResponse",
    "RecordRefResponse",
    "RecordSearchResponse",
    "RecordSearchRowResponse",
    "RecordTypeBriefResponse",
    "RecordTypeDetailResponse",
    "RecordTypeRowResponse",
    "RecordTypesResponse",
    "RecordVersionResponse",
    "RecordVersionsResponse",
    "RecordViolationRowResponse",
    "RecordViolationsResponse",
    "RecordWriteResponse",
    "ReloginResponse",
    "RepeatResponse",
    "ReviewResponse",
    "SaveSourceResponse",
    "SavedViewResponse",
    "SavedViewsResponse",
    "SecuritySettingsResponse",
    "SettingsSourceCardResponse",
    "SettingsSourceFieldResponse",
    "SettingsSourcesResponse",
    "SkippedItemResponse",
    "SlippedEntryResponse",
    "SourceCardResponse",
    "SourceStatusResponse",
    "SourcesListResponse",
    "SyncResultResponse",
    "SyncResultsMapResponse",
    "SyncRulesResponse",
    "TabCountsResponse",
    "TagCountResponse",
    "TagsListResponse",
    "TaskRowResponse",
    "TaskStatusResponse",
    "TasksByProjectResponse",
    "TasksViewResponse",
    "TodayResponse",
    "TodayViewResponse",
    "TodayWeekResponse",
    "TreeBriefResponse",
    "TreeLevelResponse",
    "TreeNodeResponse",
    "UnlinkResponse",
    "WireModel",
    "omit_none",
]
