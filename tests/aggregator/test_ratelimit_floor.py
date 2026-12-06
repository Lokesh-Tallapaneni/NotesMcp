from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import RateLimitFloorReached
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SourceStatus, SyncResult
from tests.providers._context import source_context


class _FakeSource(BaseSource):
    def __init__(self, *, ratelimit_remaining: int | None) -> None:
        self.name = "github"
        self.is_remote = True
        self.identity = ""
        self.sync_calls = 0
        self._ratelimit_remaining = ratelimit_remaining

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        self.sync_calls += 1
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=0,
            ratelimit_remaining=self._ratelimit_remaining,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


@pytest.mark.asyncio
async def test_manual_sync_raises_when_below_floor(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = _FakeSource(ratelimit_remaining=10)
        svc = AggregatorService(
            cache=cache,
            sources={"github": src},
            settings=Settings(github_ratelimit_floor=50),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        with pytest.raises(RateLimitFloorReached) as exc:
            await svc.sync_source("github")
        assert exc.value.remaining == 10
        assert exc.value.floor == 50
        assert src.sync_calls == 0
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_manual_sync_proceeds_when_at_or_above_floor(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = _FakeSource(ratelimit_remaining=50)
        svc = AggregatorService(
            cache=cache,
            sources={"github": src},
            settings=Settings(github_ratelimit_floor=50),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        await svc.sync_source("github")
        assert src.sync_calls == 1
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_github_source_sync_refused_by_floor_makes_no_http(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """When AggregatorService refuses the sync, the GitHub source does no HTTP."""
    from notesmcp.sources.github.source import GitHubSource

    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        settings = Settings(
            github_token="ghp_x",
            github_login="me",
            github_owners="me/repo",
            github_ratelimit_floor=50,
        )
        source = GitHubSource(source_context(cache, "github", settings))
        # Prime a low remaining budget directly so the floor triggers without HTTP.
        source._client._ratelimit_remaining = 10
        source._last_sync_at = datetime.now(UTC)

        svc = AggregatorService(
            cache=cache,
            sources={"github": source},
            settings=settings,
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get("https://api.github.com/repos/me/repo/issues").mock(
                return_value=httpx.Response(200, json=[])
            )
            with pytest.raises(RateLimitFloorReached):
                await svc.sync_source("github")
            assert not route.called
    finally:
        await cache.close()
