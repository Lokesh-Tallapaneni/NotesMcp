"""Syncing and reading one source go through AggregatorService for every provider name.

Each source's sync must run through ``AggregatorService.sync_source(name)`` and its status must
come from the source, never from a single-backend adapter.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import NotConfiguredError
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SyncResult, SyncState
from notesmcp.web.api.sources import get_source

pytestmark = pytest.mark.asyncio


class _NoopSource(BaseSource):
    """SourceProvider test double for sync routing tests."""

    identity = ""

    def __init__(self, name: str, *, is_remote: bool = True) -> None:
        self.name = name
        self.is_remote = is_remote
        self.sync_calls = 0
        self.gate = asyncio.Event()
        self.gate.set()

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        self.sync_calls += 1
        await self.gate.wait()
        return SyncResult(items_upserted=3, items_deleted=1, duration_ms=42, outcome="ok")

    def sync_state(self) -> SyncState:
        return SyncState(
            name=self.name,
            last_sync_at=None,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": self.is_remote}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


@pytest_asyncio.fixture
async def svc_all_sources(tmp_path) -> AsyncIterator[AggregatorService]:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    settings = Settings()
    svc = AggregatorService(
        cache=cache,
        sources={
            "local": _NoopSource("local", is_remote=False),
            "github": _NoopSource("github"),
            "todoist": _NoopSource("todoist"),
            "azure": _NoopSource("azure"),
            "notion": _NoopSource("notion"),
            "dropbox": _NoopSource("dropbox"),
        },
        settings=settings,
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    try:
        yield svc
    finally:
        await cache.close()


@pytest_asyncio.fixture
async def svc_without_remote_sources(tmp_path) -> AsyncIterator[AggregatorService]:
    """AggregatorService with only the local pseudo-source — used to assert
    that absent backends still surface adapter_error rather than silently
    returning ok."""
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    settings = Settings()
    svc = AggregatorService(
        cache=cache,
        sources={"local": _NoopSource("local", is_remote=False)},
        settings=settings,
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    try:
        yield svc
    finally:
        await cache.close()


@pytest.mark.parametrize("name", ["github", "todoist", "azure", "notion"])
async def test_sync_routes_through_aggregator(
    svc_all_sources: AggregatorService,
    name: str,
) -> None:
    result = await svc_all_sources.sync_source(name)
    assert result.outcome == "ok"
    assert result.items_upserted == 3
    assert result.items_deleted == 1
    assert result.duration_ms == 42
    assert svc_all_sources._sources[name].sync_calls == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize("name", ["github", "todoist", "azure", "notion", "dropbox"])
async def test_sync_status_routes_through_aggregator(
    svc_all_sources: AggregatorService,
    name: str,
) -> None:
    store = svc_all_sources.cache.get_source_store(name)
    for n in range(2):
        await store.upsert_item(external_id=f"e{n}", title=f"item {n}")
    status = (await get_source(svc_all_sources, name)).model_dump()
    assert status["name"] == name
    assert status["items_total"] == 2  # counted in the cache, not reported by the provider
    assert status["error"] is None


@pytest.mark.parametrize("name", ["github", "todoist", "azure", "notion", "dropbox"])
async def test_sync_raises_when_source_not_configured(
    svc_without_remote_sources: AggregatorService, name: str
) -> None:
    with pytest.raises(NotConfiguredError) as ei:
        await svc_without_remote_sources.sync_source(name)
    assert ei.value.source == name
    assert ei.value.status == 409
