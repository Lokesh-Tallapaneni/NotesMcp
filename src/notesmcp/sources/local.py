"""LocalSource — the pseudo-source that owns rows where source='local'.

No remote API, no identity, no sync work. Exists so the aggregator can
treat 'local' uniformly with remote sources (one tile on the dashboard
strip, one entry in list_sources MCP tool, etc.).
"""

from __future__ import annotations

from datetime import datetime

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult
from notesmcp.cache.unified import UnifiedCache


class LocalSource:
    name = "local"
    is_remote = False

    def __init__(self, *, cache: UnifiedCache) -> None:
        self._cache = cache

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        # No remote → nothing to pull. Always returns "ok" with zero deltas.
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        rows = await self._cache.find_items_raw(source="local")
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=len(rows),
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": "local", "identity": {}, "is_remote": False}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=0, exc_class=None)


__all__ = ["LocalSource"]
