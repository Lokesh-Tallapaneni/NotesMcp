"""The provider contract: what a source implements and the results it returns.

A source is one configured external system (an issue tracker, a notes app, a file store) or the
`local` pseudo-source.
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
    runtime_checkable,
)

from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry import lookup
from notesmcp.registry.spec import Capability

if TYPE_CHECKING:
    from notesmcp.providers.context import ProviderContext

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
class SyncState:
    """What a provider knows about its own syncing, held in memory: reading it runs no query."""

    name: str
    last_sync_at: datetime | None
    ratelimit_remaining: int | None
    ratelimit_resets_at: datetime | None
    last_error: str | None
    next_retry_after: datetime | None
    # Conditions that did not fail the sync but leave the cache incomplete.
    warnings: tuple[str, ...] = ()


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

    name: str
    is_remote: bool
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema]

    @classmethod
    async def from_context(cls, ctx: ProviderContext) -> SourceProvider:
        """Build the provider from what it is given; required credentials are checked here."""
        ...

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

    def sync_state(self) -> SyncState: ...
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


@dataclass(frozen=True, slots=True, kw_only=True)
class ProjectPerson:
    """Someone a source lets you assign or mention in one of its projects.

    ``person_id`` is what an assignee write and a mention token carry (a login, a user id, an
    email); ``detail`` tells two people with the same name apart; ``native_id`` is any other id
    the source needs to write a mention (an identity GUID, say).
    """

    person_id: str
    display_name: str
    detail: str | None = None
    native_id: str | None = None


@runtime_checkable
class PeopleSource(Protocol):
    """A source that lists the people of a project.

    A source declaring it also writes stored ``@[Name](person:id)`` tokens (core/mentions.py) in
    bodies and comments as its own mentions, and reads its mentions back as tokens.
    """

    # Why nobody can be assigned when a project lists no one ("Only shared ... can assign.").
    people_unavailable_note: str | None

    async def list_people(self, *, project_external_id: str) -> list[ProjectPerson]:
        """Everyone who can be assigned in the project, as the provider lists them now."""
        ...

    def body_as_read_back(self, body: str) -> str:
        """``body`` as the next sync reads it back, so a written body is cached in that form."""
        ...


def people_capable(source: object, name: str) -> TypeGuard[PeopleSource]:
    """The registry declares people for ``name`` and ``source`` implements it."""
    return lookup.has_capability(name, Capability.PEOPLE) and isinstance(source, PeopleSource)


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
    ) -> Comment:
        """Post ``body`` and return the comment as the provider stored it."""
        ...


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
    "Comment",
    "CommentReadableSource",
    "HealthCheck",
    "PeopleSource",
    "ProjectPerson",
    "RemoteHit",
    "RemoteSearchableSource",
    "RemoteWriter",
    "SourceProvider",
    "SyncOutcome",
    "SyncResult",
    "SyncState",
    "WebhookAcceptingSource",
    "WebhookResult",
    "people_capable",
    "searchable",
]
