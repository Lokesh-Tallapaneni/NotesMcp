"""Defaults every source inherits, so a provider only writes what is specific to it."""

from __future__ import annotations

from collections.abc import Mapping

from notesmcp.aggregator.provider import WebhookResult


class BaseSource:
    """Shared source behaviour. Subclasses set ``name`` and override what they support."""

    name: str
    _last_error: str | None = None

    def note_sync_failure(self, error: str) -> None:
        """Remember an error raised out of ``sync`` so the source shows as failing, not healthy."""
        self._last_error = error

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
