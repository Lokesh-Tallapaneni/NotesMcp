"""Sources: status, sync results and health checks."""

from __future__ import annotations

from pydantic import Field

from notesmcp.web.schemas._base import IsoDatetimeOpt, WireModel
from notesmcp.web.schemas.common import PageFields


class HealthCheckResponse(WireModel):
    """Live health-check result for one source."""

    healthy: bool
    latency_ms: int
    exc_class: str | None
    warnings: list[str] = Field(default=[])


class SourceStatusResponse(WireModel):
    """Per-source diagnostic snapshot (source_status endpoint + backend_sync_status)."""

    name: str
    last_sync_at: IsoDatetimeOpt
    items_total: int
    ratelimit_remaining: int | None
    ratelimit_resets_at: IsoDatetimeOpt
    error: str | None
    next_retry_after: IsoDatetimeOpt
    warnings: list[str] = Field(default=[])
    # get_source(live=true) only: the provider ping.
    live: HealthCheckResponse | None = None


class SourceCardResponse(WireModel):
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
    warnings: list[str] = Field(default=[])
    # From the provider registry, so a client names a new provider without a table of its own.
    title: str
    short_code: str
    hide_ref: bool
    # When the provider's rate limit frees up; null when none is known.
    ratelimit_remaining: int | None
    ratelimit_resets_at: IsoDatetimeOpt
    next_retry_after: IsoDatetimeOpt
    # list_sources(source=..., live=true) only: the provider ping.
    live: HealthCheckResponse | None = None


class SyncResultResponse(WireModel):
    """Outcome of a single sync_source call."""

    items_upserted: int
    items_deleted: int
    duration_ms: int
    outcome: str
    error: str | None


class SourcesListResponse(PageFields):
    items: list[SourceCardResponse]
    # "ok" once the database answered; an unreachable one fails the call.
    database: str
    # Stable random id of this server; unchanged by restarts, upgrades and a new address.
    instance_id: str


class SyncResultsMapResponse(WireModel):
    """{results: {source_name: SyncResultResponse}} — sync_all / sync tool."""

    results: dict[str, SyncResultResponse]


class WebhookAckResponse(WireModel):
    """A provider webhook was accepted; ``replay`` when this delivery was already handled."""

    ok: bool = True
    detail: str
    replay: bool = False


class SyncRulesResponse(WireModel):
    """How background syncing is configured (read-only)."""

    interval_secs: int
    background_sync: bool
    archive_retention_days: int
    env_var: str
