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
from typing import TYPE_CHECKING, ClassVar, Literal, Protocol, TypedDict, runtime_checkable

from notesmcp.core.models import LOCAL_SOURCE, is_local  # re-export from new home (F2a)
from notesmcp.credentials.schema import CredentialSchema

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

SourceName = str  # narrow later if needed; kept as a str alias here for
# back-compat — the enum `core.models.SourceName` is the domain type.
HealthLight = Literal["green", "amber", "red", "grey"]
# "partial": the run hit its item or time cap; progress is checkpointed and the next run resumes.
SyncOutcome = Literal[
    "ok", "partial", "failed", "skipped_ratelimit", "skipped_auth_locked", "not_configured"
]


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
    """Every source implements this — reads, sync, health, identity.

    Write and webhook support are separate capability protocols
    (``WritableSource``, ``LabelableSource``, ``WebhookAcceptingSource``);
    F11 split them out so the aggregator can narrow via ``isinstance``
    instead of probing via ``getattr(source, op, None)``, and so a source
    that only reads is not required to fake unsupported write methods.
    """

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


# ---------------------------------------------------------------------------
# Capability protocols (F11)
# ---------------------------------------------------------------------------
#
# The aggregator narrows via ``isinstance`` on these instead of probing by
# string with ``getattr(source, op, None)``. A source that declares itself
# WritableSource but misses `set_body` fails mypy at the source itself —
# the type checker stops being told to accept a claim the runtime later
# refutes. Absence is still surfaced by the aggregator as ReadOnlyError.


@dataclass(frozen=True, slots=True)
class RemoteHit:
    """A provider search result that is not (yet) in the local cache."""

    source: str
    external_id: str
    title: str
    url: str | None = None
    state: str | None = None


@runtime_checkable
class RemoteSearchableSource(Protocol):
    """A source that can search its provider live and import one result into the cache."""

    async def search_remote(self, text: str, limit: int) -> list[RemoteHit]: ...
    async def import_remote(self, external_id: str) -> str: ...


@dataclass(frozen=True, slots=True)
class Comment:
    """One comment on a provider item."""

    author: str
    body: str
    created_at: str


@runtime_checkable
class CommentReadableSource(Protocol):
    """A source that can read the comment thread of one of its items."""

    async def list_comments(
        self, *, external_id: str, external_url: str | None, limit: int
    ) -> list[Comment]: ...


@runtime_checkable
class WritableSource(Protocol):
    """A source that can push edits back to the remote system."""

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


@runtime_checkable
class LabelableSource(Protocol):
    """A source that can add or remove labels/tags on remote items."""

    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None: ...
    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None: ...


@runtime_checkable
class WebhookAcceptingSource(Protocol):
    """A source that verifies + processes inbound webhook deliveries.

    Sources opt in by declaring both this method and a ``webhook_secret``
    CredentialField for HMAC verification.
    """

    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult: ...


__all__ = [
    "LOCAL_SOURCE",
    "Comment",
    "CommentReadableSource",
    "HealthCheck",
    "HealthLight",
    "LabelableSource",
    "RemoteHit",
    "RemoteSearchableSource",
    "SourceCard",
    "SourceName",
    "SourceProvider",
    "SourceStatus",
    "SyncOutcome",
    "SyncResult",
    "WebhookAcceptingSource",
    "WebhookResult",
    "WritableSource",
    "is_local",
]
