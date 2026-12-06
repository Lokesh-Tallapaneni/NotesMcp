"""UnconfiguredSource — a SourceProvider stub for sources without credentials.

Registered by the aggregator registry when is_source_configured() returns False
for a source name. Exposes the source's CREDENTIAL_SCHEMA so the UI renders a
card; every operational method raises NotConfiguredError so callers must
explicitly handle it. Background sync is gated separately in AggregatorService
to avoid raising the exception every cycle — see _run_sync.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import NotConfiguredError
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry.spec import CAPABILITY_VERBS

# Verbs the aggregator finds by isinstance on a capability protocol (comment reads, remote
# search): the stub leaves them out so an unconfigured source never looks capable.
ABSENT_ON_STUB = frozenset({"list_comments", "search_remote", "import_remote"})

if TYPE_CHECKING:
    from notesmcp.config import Settings

# Class-level placeholder so the Protocol's CREDENTIAL_SCHEMA: ClassVar slot is
# satisfied for static analysis. Each instance overrides it with the real
# per-source schema in __init__.
_EMPTY_SCHEMA = CredentialSchema(source="", title="", fields=())


class UnconfiguredSource:
    """A source whose required credentials are not yet set, or whose saved ones failed to build."""

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = _EMPTY_SCHEMA

    def __init__(self, *, name: str, schema: CredentialSchema, error: str | None = None) -> None:
        self.name = name
        self.error = error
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

    def identity_matches(self, value: str) -> bool:
        return False

    def note_sync_failure(self, error: str) -> None:
        return None

    def restore_sync_state(self, *, last_sync_at: datetime | None, last_error: str | None) -> None:
        return None

    async def close(self) -> None:
        return None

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
            last_error=self.error,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True, "configured": False}

    async def health_check(self) -> HealthCheck:
        # Distinct from a normal failure: callers can introspect exc_class to
        # render a "needs configuration" tile rather than a red "auth failed".
        return HealthCheck(healthy=False, latency_ms=0, exc_class="NotConfiguredError")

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


def _refusing(verb: str) -> Callable[..., Awaitable[None]]:
    async def refuse(self: UnconfiguredSource, **_: object) -> None:
        raise NotConfiguredError(self.name)

    refuse.__name__ = refuse.__qualname__ = verb
    return refuse


# Every other capability verb is generated, so a new verb cannot be forgotten here.
for _verb in sorted({v for verbs in CAPABILITY_VERBS.values() for v in verbs}):
    if _verb not in ABSENT_ON_STUB and _verb not in vars(UnconfiguredSource):
        setattr(UnconfiguredSource, _verb, _refusing(_verb))


def is_unconfigured(source: object) -> bool:
    """True for the placeholder standing in for a source with no saved credentials."""
    return isinstance(source, UnconfiguredSource)


__all__ = ["ABSENT_ON_STUB", "UnconfiguredSource", "is_unconfigured"]
