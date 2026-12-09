"""Defaults every source inherits, so a provider only writes what is specific to it."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from notesmcp.providers.contract import SyncState, WebhookResult
from notesmcp.providers.kit import is_assigned_to_me


class RateLimitedClient(Protocol):
    """The rate-limit view an HTTP client keeps from its last response."""

    @property
    def ratelimit_remaining(self) -> int | None: ...

    @property
    def ratelimit_reset_wallclock(self) -> datetime | None: ...

    @property
    def next_retry_after(self) -> datetime | None: ...


class BaseSource:
    """Shared source behaviour. Subclasses set ``name`` and override what they support."""

    name: str
    # Shown instead of an assignee picker when a project lists nobody (a PeopleSource sets it).
    people_unavailable_note: str | None = None
    _last_error: str | None = None
    _last_sync_at: datetime | None = None

    if TYPE_CHECKING:

        @property
        def identity(self) -> str: ...

    def body_as_read_back(self, body: str) -> str:
        """A source that reads its own mentions back as tokens caches a body as written."""
        return body

    def identity_matches(self, value: str) -> bool:
        """True when ``value`` names this source's user, by the same rule its sync uses."""
        return is_assigned_to_me(self.identity, [value])

    async def close(self) -> None:
        """Release clients and connections; sources holding none keep this no-op."""

    def sync_state(self) -> SyncState:
        """The last sync's outcome, the client's rate limits and the warnings, from memory."""
        client = self.rate_limited_client()
        return SyncState(
            name=self.name,
            last_sync_at=self._last_sync_at,
            ratelimit_remaining=client.ratelimit_remaining if client else None,
            ratelimit_resets_at=client.ratelimit_reset_wallclock if client else None,
            last_error=self._last_error,
            next_retry_after=client.next_retry_after if client else None,
            warnings=self.status_warnings(),
        )

    def rate_limited_client(self) -> RateLimitedClient | None:
        """The HTTP client whose rate limits the state reports; None for a source without one."""
        return None

    def status_warnings(self) -> tuple[str, ...]:
        """Conditions that did not fail the sync but leave the cache incomplete."""
        return ()

    def note_sync_failure(self, error: str) -> None:
        """Remember an error raised out of ``sync`` so the source shows as failing, not healthy."""
        self._last_error = error

    def restore_sync_state(self, *, last_sync_at: datetime | None, last_error: str | None) -> None:
        """Take back the sync outcome persisted before a restart."""
        self._last_sync_at = last_sync_at
        self._last_error = last_error

    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult:
        """Reject a delivery: a source that receives webhooks overrides this."""
        return WebhookResult(
            accepted=False,
            triggered_sync=False,
            changed_item_ids=[],
            detail=f"{self.name} source has no webhook",
        )


__all__ = ["BaseSource", "RateLimitedClient"]
