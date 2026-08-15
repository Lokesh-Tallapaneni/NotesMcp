"""LocalSource — the pseudo-source that owns rows where source='local'.

No remote API, no identity, no sync work. Exists so the aggregator can
treat 'local' uniformly with remote sources (one tile on the dashboard
strip, one entry in list_sources MCP tool, etc.).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import ClassVar

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.models import SourceName
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry import source_provider


@source_provider(name=SourceName.LOCAL.value, title="Local")
class LocalSource:
    name = SourceName.LOCAL.value
    is_remote = False
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = CredentialSchema(
        source="local",
        title="Local",
        fields=(),
    )

    def __init__(self, *, cache: UnifiedCache) -> None:
        self._cache = cache

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> LocalSource:
        return cls(cache=cache)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        # No remote → nothing to pull. Always returns "ok" with zero deltas.
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        rows = await self._cache.find_item_rows(source="local")
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=len(rows),
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    @property
    def identity(self) -> str:
        return ""

    async def backend_info(self) -> dict[str, object]:
        return {"backend": "local", "identity": {}, "is_remote": False}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=0, exc_class=None)

    # Local items go through UnifiedCache writes directly — the aggregator never
    # routes write-through here, so mark_done / mark_undone / set_body / set_due
    # are intentionally absent.

    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult:
        # Local has no external system to receive webhooks from.
        return WebhookResult(
            accepted=False,
            triggered_sync=False,
            changed_item_ids=[],
            detail="local source has no webhook",
        )


__all__ = ["LocalSource"]
