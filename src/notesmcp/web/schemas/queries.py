"""Read queries: listings, triage buckets, activity, summaries and the item filter."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from notesmcp.core.clock import LocalDay
from notesmcp.core.ids import TagId
from notesmcp.core.models import ItemQuery
from notesmcp.services.item_queries import build_item_query
from notesmcp.web.schemas._base import WireModel, drop_generated_titles
from notesmcp.web.schemas.items import ItemResponse
from notesmcp.web.schemas.tasks import TaskStatusResponse

# Callers use `total` to render "showing 100 of 847" and `next_offset` to
# fetch the next page without recomputing `offset + len(items)` themselves.
# Both are optional: `None` means the handler couldn't populate it cheaply
# (e.g. a COUNT(*) would need an extra query, or the operation is
# consumption-based like agent_drain rather than paginated). Handlers that
# already load the full result set to slice a window populate them for free.


class TodayResponse(WireModel):
    overdue: list[ItemResponse]
    due_today: list[ItemResponse]
    snoozed_waking_today: list[ItemResponse]
    recently_done: list[ItemResponse]
    planned_today: list[ItemResponse] = Field(default=[])
    truncated: dict[str, bool]
    totals: dict[str, int] | None = None


class ReviewResponse(WireModel):
    created: list[ItemResponse]
    completed: list[ItemResponse]
    still_open: list[ItemResponse]
    stale: list[ItemResponse]
    truncated: dict[str, bool]
    totals: dict[str, int] | None = None


class ActivityEventResponse(WireModel):
    kind: str
    item_id: str
    item_title: str
    at: str
    actor: str | None = None


class RecentActivityResponse(WireModel):
    events: list[ActivityEventResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None


class SearchedSourceResponse(WireModel):
    """One source covered by a search, so callers know what the results could not include."""

    name: str
    state: str  # ok | stale | failing
    last_sync_age_secs: int | None


class RemoteHitResponse(WireModel):
    """A provider search result that was never synced; import it to work with it here."""

    source: str
    external_id: str
    title: str
    url: str | None = None
    state: str | None = None
    synced: bool = False


class HealthResponse(WireModel):
    """One-call health: database, per-source state, key counts."""

    status: str
    database: str
    sources: dict[str, str]
    not_configured: list[str]
    # How long a create's idempotency key is remembered; clients may resend within this window.
    idempotency_ttl_days: int | None = None
    # Stable random id of this server; unchanged by restarts, upgrades and a new address.
    instance_id: str | None = None


class SummaryRowResponse(WireModel):
    group: list[str]
    count: int
    open: int
    done: int
    overdue: int
    waiting: int


class SummaryResponse(WireModel):
    """Group-by summary: one row per combination of the requested dimensions."""

    group_by: list[str]
    rows: list[SummaryRowResponse]


class StatsResponse(WireModel):
    """Workspace counts for planning: by source/project and created/done per day."""

    total: int
    by_source: dict[str, dict[str, int]]
    by_project: dict[str, dict[str, int]]
    created_per_day: dict[str, int]
    done_per_day: dict[str, int]
    done_unreviewed: int = 0


class ItemsListResponse(WireModel):
    items: list[ItemResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None
    # Keyset paging: pass next_cursor back as `cursor`; truncated is exact (no guessing at limit).
    next_cursor: str | None = None
    # With with_status=true: status, days_overdue, waiting_on per task id (as tasks/statuses).
    statuses: dict[str, TaskStatusResponse] | None = None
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


class ItemQueryRequest(BaseModel):
    """The find_items list filters. Unknown fields are refused."""

    # Same fields as find_items' list filters, read by the same build_item_query (guarded by
    # tests/web/test_bulk_filter_matches_find_items.py); a misspelt filter would otherwise be
    # dropped and the bulk action would run on every item.
    model_config = ConfigDict(extra="forbid", json_schema_extra=drop_generated_titles)

    project_id: str | None = None
    tag_ids: list[str] = Field(default=[])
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
    no_project: bool = False
    assigned_to_me: bool | None = None
    updated_before: str | None = None
    created_after: str | None = None
    done_after: str | None = None
    has_due: bool | None = None
    tags: list[str] | None = None
    archived_only: bool | None = None
    pinned: bool | None = None

    def to_domain(
        self, day: LocalDay, tag_ids: frozenset[TagId] | None = None
    ) -> tuple[ItemQuery, str | None]:
        """Build an ``ItemQuery`` + optional source name; dates are read in ``day``'s zone.

        ``tag_ids`` replaces ``self.tag_ids`` once the caller has resolved ``tags`` names.
        """
        filters = self.model_dump(exclude={"tag_ids", "tags", "source"})
        resolved = frozenset(TagId(t) for t in self.tag_ids) if tag_ids is None else tag_ids
        return build_item_query(day, tag_ids=resolved, **filters), self.source


# The MCP-visible action-dispatched handlers (bulk_apply, manage_project,
# manage_dependency, manage_tag, manage_link) stay on individual `Body(embed=True)`
# params — the MCP wire format is flat top-level arguments, and a single
# BaseModel body would force callers to nest under `body: {...}`. Their
# `action` params are typed as ``Literal[…]`` directly on the handler
# signature so a bad value 422s at request validation, no wire-shape
# change needed.
