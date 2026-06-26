"""SourceProvider protocol and supporting dataclasses.

A source is a single configured external system (GitHub, Notion, Azure
DevOps, Todoist, Dropbox/S3/GDrive blob) plus the `local` pseudo-source.
Each implementation is responsible for syncing its own rows into the
unified items table; reads always go through AggregatorService.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar, Final, Literal, Protocol, TypedDict

from notesmcp.credentials.schema import CredentialSchema

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

SourceName = str  # narrow later if needed
HealthLight = Literal["green", "amber", "red", "grey"]
SyncOutcome = Literal["ok", "failed", "skipped_ratelimit", "skipped_auth_locked"]

# Pseudo-source name for the local backend. Used wherever code distinguishes
# the local store from remote providers (read-only guards, source registry).
LOCAL_SOURCE: Final[SourceName] = "local"


def is_local(name: SourceName) -> bool:
    """True if `name` refers to the local pseudo-source."""
    return name == LOCAL_SOURCE


class WebhookResult(TypedDict):
    """Outcome of a single inbound webhook delivery."""

    accepted: bool
    triggered_sync: bool
    changed_item_ids: list[str]
    detail: str


@dataclass(frozen=True, slots=True)
class SyncResult:
    items_upserted: int
    items_deleted: int
    duration_ms: int
    outcome: SyncOutcome
    error: str | None = None


@dataclass(frozen=True, slots=True)
class SourceStatus:
    name: SourceName
    last_sync_at: datetime | None
    items_cached: int
    ratelimit_remaining: int | None
    ratelimit_resets_at: datetime | None
    last_error: str | None
    next_retry_after: datetime | None


@dataclass(frozen=True, slots=True)
class SourceCard:
    name: SourceName
    identity: str
    is_remote: bool
    items_total: int
    assigned_to_me: int
    last_sync_at: datetime | None
    last_sync_age_secs: int | None
    health: HealthLight
    error: str | None
    unconfigured: bool = False


@dataclass(frozen=True, slots=True)
class HealthCheck:
    healthy: bool
    latency_ms: int
    exc_class: str | None


class SourceProvider(Protocol):
    name: SourceName
    is_remote: bool
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema]

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> SourceProvider: ...

    @property
    def identity(self) -> str:
        """Return the user identity assigned-to filters use, or '' if N/A."""
        ...

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult: ...
    async def sync_status(self) -> SourceStatus: ...
    async def backend_info(self) -> dict[str, object]: ...
    async def health_check(self) -> HealthCheck: ...

    # Optional write-through methods — declared so static analysis sees them as
    # part of the surface, but enforcement is at runtime via getattr() lookup
    # so test doubles and providers that don't support a given op stay valid.
    # Concrete providers override the operations they support; the aggregator
    # treats absence (AttributeError) or NotImplementedError as "not supported"
    # and surfaces ReadOnlyError.
    async def mark_done(self, *, external_id: str, external_url: str | None) -> None: ...
    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None: ...
    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None: ...
    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None: ...
    async def add_comment(
        self, *, external_id: str, external_url: str | None, body: str
    ) -> None: ...
    async def set_assignee(
        self, *, external_id: str, external_url: str | None, assignee: str | None
    ) -> None: ...
    async def set_remote_status(
        self, *, external_id: str, external_url: str | None, status: str
    ) -> None: ...
    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None: ...
    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None: ...

    # Optional push-notification surface. Providers that support webhooks
    # override; the default returns accepted=False so the receiver route can
    # 400 without leaking any provider-specific behavior. Sources opt in by
    # also declaring a `webhook_secret` CredentialField for HMAC verification.
    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult: ...


__all__ = [
    "LOCAL_SOURCE",
    "HealthCheck",
    "HealthLight",
    "SourceCard",
    "SourceName",
    "SourceProvider",
    "SourceStatus",
    "SyncOutcome",
    "SyncResult",
    "WebhookResult",
    "is_local",
]
