"""UnconfiguredSource — a SourceProvider stub for sources without credentials.

Registered by the aggregator registry when is_source_configured() returns False
for a source name. Exposes the source's CREDENTIAL_SCHEMA so the UI renders a
card; every operational method raises NotConfiguredError so callers must
explicitly handle it. Background sync is gated separately in AggregatorService
to avoid raising the exception every cycle — see _run_sync.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import NotConfiguredError
from notesmcp.credentials.schema import CredentialSchema

if TYPE_CHECKING:
    from notesmcp.config import Settings

# Class-level placeholder so the Protocol's CREDENTIAL_SCHEMA: ClassVar slot is
# satisfied for static analysis. Each instance overrides it with the real
# per-source schema in __init__.
_EMPTY_SCHEMA = CredentialSchema(source="", title="", fields=())


class UnconfiguredSource:
    """A source whose required credentials are not yet set."""

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = _EMPTY_SCHEMA

    def __init__(self, *, name: str, schema: CredentialSchema) -> None:
        self.name = name
        self.is_remote = True
        # Override the class-level placeholder on this instance. mypy disallows
        # writing to a ClassVar via the instance, but that's exactly what we need
        # here so each stub carries its source's real schema.
        self.CREDENTIAL_SCHEMA = schema  # type: ignore[misc]

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None], settings: Settings
    ) -> UnconfiguredSource:
        # Stubs are constructed directly with their schema; never reached in
        # practice but satisfies the SourceProvider Protocol surface.
        raise NotConfiguredError("unknown")

    @property
    def identity(self) -> str:
        return ""

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        raise NotConfiguredError(self.name)

    async def sync_status(self) -> SourceStatus:
        # Surface a tile-friendly status without raising; callers (dashboard,
        # list_sources) need this to render the "needs configuration" card.
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=0,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True, "configured": False}

    async def health_check(self) -> HealthCheck:
        # Distinct from a normal failure: callers can introspect exc_class to
        # render a "needs configuration" tile rather than a red "auth failed".
        return HealthCheck(healthy=False, latency_ms=0, exc_class="NotConfiguredError")

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        raise NotConfiguredError(self.name)

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        raise NotConfiguredError(self.name)

    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None:
        raise NotConfiguredError(self.name)

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        raise NotConfiguredError(self.name)

    async def add_comment(self, *, external_id: str, external_url: str | None, body: str) -> None:
        raise NotConfiguredError(self.name)

    async def set_assignee(
        self, *, external_id: str, external_url: str | None, assignee: str | None
    ) -> None:
        raise NotConfiguredError(self.name)

    async def set_remote_status(
        self, *, external_id: str, external_url: str | None, status: str
    ) -> None:
        raise NotConfiguredError(self.name)

    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        raise NotConfiguredError(self.name)

    async def set_repeat(
        self, *, external_id: str, external_url: str | None, phrase: str | None
    ) -> None:
        raise NotConfiguredError(self.name)

    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        raise NotConfiguredError(self.name)

    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult:
        # Source not configured: refuse instead of raising — the route handler
        # already 503s on `is_configured` before reaching here, but stay defensive.
        return WebhookResult(
            accepted=False,
            triggered_sync=False,
            changed_item_ids=[],
            detail=f"source {self.name} unconfigured",
        )


def is_unconfigured(source: object) -> bool:
    """True for the placeholder standing in for a source with no saved credentials."""
    return isinstance(source, UnconfiguredSource)


__all__ = ["UnconfiguredSource"]
