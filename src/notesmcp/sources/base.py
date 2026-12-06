"""Defaults every source inherits, so a provider only writes what is specific to it."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from notesmcp.aggregator.provider import WebhookResult


class BaseSource:
    """Shared source behaviour. Subclasses set ``name`` and override what they support."""

    name: str
    _last_error: str | None = None
    _last_sync_at: datetime | None = None

    if TYPE_CHECKING:

        @property
        def identity(self) -> str: ...

    def identity_matches(self, value: str) -> bool:
        """True when ``value`` names this source's user; case is ignored (override to change)."""
        if not value or not self.identity:
            return False
        return value.casefold() == self.identity.casefold()

    async def close(self) -> None:
        """Release clients and connections; sources holding none keep this no-op."""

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
        """Reject a delivery: most sources receive no webhooks (GitHub overrides this)."""
        return WebhookResult(
            accepted=False,
            triggered_sync=False,
            changed_item_ids=[],
            detail=f"{self.name} source has no webhook",
        )


__all__ = ["BaseSource"]
