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
from typing import (
    TYPE_CHECKING,
    ClassVar,
    Literal,
    Protocol,
    TypedDict,
    TypeGuard,
    get_args,
    runtime_checkable,
)

from notesmcp.core.models import LOCAL_SOURCE, is_local  # re-exported for the aggregator
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry import lookup
from notesmcp.registry.spec import Capability

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings

# A registered provider name (see notesmcp.registry).
SourceName = str
HealthLight = Literal["green", "amber", "red", "grey"]
# A source's state, decided once by ``SyncCollaborator.source_state``; the light is derived from it.
SourceState = Literal["ok", "stale", "failing", "never_synced", "not_configured"]
# Every state word ``SourceCard.state`` can report; pages are told the list so none is shown as ok.
SOURCE_STATES: tuple[str, ...] = get_args(SourceState)
_LIGHT: dict[str, HealthLight] = {
    "ok": "green",
    "stale": "amber",
    "failing": "red",
    "never_synced": "grey",
    "not_configured": "amber",
}
# "partial": the run hit its item or time cap; progress is checkpointed and the next run resumes.
SyncOutcome = Literal["ok", "partial", "failed", "skipped_ratelimit", "not_configured"]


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
    # Conditions that did not fail the sync but leave the cache incomplete.
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SourceCard:
    name: SourceName
    identity: str
    is_remote: bool
    items_total: int
    assigned_to_me: int
    last_sync_at: datetime | None
    last_sync_age_secs: int | None
    state: SourceState
    error: str | None
    unconfigured: bool = False
    warnings: tuple[str, ...] = ()

    @property
    def health(self) -> HealthLight:
        """The traffic light for this state (the agent briefing counts sources by it)."""
        return _LIGHT[self.state]


@dataclass(frozen=True, slots=True)
class HealthCheck:
    healthy: bool
    latency_ms: int
    exc_class: str | None
    # Accepted, but something the source needs is missing (a column, a scope).
    warnings: tuple[str, ...] = ()


class SourceProvider(Protocol):
    """Every source implements this — reads, sync, health, identity.

    Optional abilities (comment reads, remote search, webhooks) are separate capability
    protocols below; a write verb is called only when the provider's registry spec declares its
    capability, and any other write surfaces as a read-only error.
    """

    name: SourceName
    is_remote: bool
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema]

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None], settings: Settings
    ) -> SourceProvider: ...

    @property
    def identity(self) -> str:
        """Return the user identity assigned-to filters use, or '' if N/A."""
        ...

    def identity_matches(self, value: str) -> bool:
        """True when ``value`` names this source's user (``BaseSource``: case-insensitive)."""
        ...

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        """Bring the cache up to date with the provider.

        ``since`` None resumes from the source's stored checkpoint and moves it forward. A given
        ``since`` is a forced re-read from that instant: it neither reads nor moves the
        checkpoint, so a one-off window cannot skip changes for the next regular run.
        """
        ...

    async def sync_status(self) -> SourceStatus: ...
    async def backend_info(self) -> dict[str, object]: ...
    async def health_check(self) -> HealthCheck: ...

    def note_sync_failure(self, error: str) -> None:
        """Remember an error raised out of ``sync`` so the source shows as failing."""
        ...

    def restore_sync_state(
        self, *, last_sync_at: datetime | None, last_error: str | None
    ) -> None: ...
    async def close(self) -> None: ...


# ---------------------------------------------------------------------------
# Capability protocols
# ---------------------------------------------------------------------------
#
# The aggregator narrows with ``isinstance`` on these optional abilities.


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


def searchable(source: object, name: str) -> TypeGuard[RemoteSearchableSource]:
    """The registry declares remote search for ``name`` and ``source`` implements it."""
    return lookup.has_capability(name, Capability.REMOTE_SEARCH) and isinstance(
        source, RemoteSearchableSource
    )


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
    ) -> list[Comment]:
        """The newest ``limit`` comments (at most 100), oldest first."""
        ...


class RemoteWriter(Protocol):
    """Every remote write verb; a source implements those its spec's capabilities declare.

    The aggregator checks the registry before narrowing a source to this type, so a verb is only
    called on a provider that declares it.
    """

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None: ...
    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None: ...
    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None: ...
    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None: ...
    async def set_assignee(
        self, *, external_id: str, external_url: str | None, assignee: str | None
    ) -> None: ...
    async def set_remote_status(
        self, *, external_id: str, external_url: str | None, status: str
    ) -> None: ...
    async def set_repeat(
        self, *, external_id: str, external_url: str | None, phrase: str | None
    ) -> None: ...
    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None: ...
    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None: ...
    async def add_comment(
        self, *, external_id: str, external_url: str | None, body: str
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
    "SOURCE_STATES",
    "Comment",
    "CommentReadableSource",
    "HealthCheck",
    "HealthLight",
    "RemoteHit",
    "RemoteSearchableSource",
    "RemoteWriter",
    "SourceCard",
    "SourceName",
    "SourceProvider",
    "SourceState",
    "SourceStatus",
    "SyncOutcome",
    "SyncResult",
    "WebhookAcceptingSource",
    "WebhookResult",
    "is_local",
    "searchable",
]
