"""LocalSource — the pseudo-source that owns rows where source='local'.

No remote API, no identity, no sync work. Exists so the aggregator can
treat 'local' uniformly with remote sources (one tile on the dashboard
strip, one entry in list_sources MCP tool, etc.).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.models import SourceName
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry.builtins import LOCAL_SPEC
from notesmcp.sources.base import BaseSource

if TYPE_CHECKING:
    from notesmcp.config import Settings


class LocalSource(BaseSource):
    name = SourceName.LOCAL.value
    is_remote = False
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = LOCAL_SPEC.credentials

    def __init__(self, *, cache: UnifiedCache) -> None:
        self._cache = cache

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None], settings: Settings
    ) -> LocalSource:
        return cls(cache=cache)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        # No remote → nothing to pull. Always returns "ok" with zero deltas.
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        items_cached = await self._cache.count_items(source="local")
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=items_cached,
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


__all__ = ["LocalSource"]
