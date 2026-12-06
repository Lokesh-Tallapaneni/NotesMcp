"""Regression tests for per-source sync tools when wired through AggregatorService.

Task 13b flipped build_service to return AggregatorService, but the per-source
sync tools previously dereferenced svc._adapter. These tests pin the routed
behavior in: each backend's sync() operation must invoke
AggregatorService.sync_source(name), and its sync_status() must read the
source's status, instead of returning AdapterError on the aggregator code path.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError, NotConfiguredError
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.base import BaseSource
from notesmcp.web.api.backends import HANDLERS

azure_sync, azure_sync_status = HANDLERS["azure"]
blob_sync, blob_sync_status = HANDLERS["blob"]
github_sync, github_sync_status = HANDLERS["github"]
notion_sync, notion_sync_status = HANDLERS["notion"]
todoist_sync, todoist_sync_status = HANDLERS["todoist"]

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

    async def sync_status(self) -> SourceStatus:
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=7,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": self.is_remote}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


_SYNC_OPS = {
    "github": github_sync,
    "todoist": todoist_sync,
    "azure": azure_sync,
    "notion": notion_sync,
    "blob": blob_sync,
}

_STATUS_OPS = {
    "github": github_sync_status,
    "todoist": todoist_sync_status,
    "azure": azure_sync_status,
    "notion": notion_sync_status,
    "blob": blob_sync_status,
}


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
            "blob": _NoopSource("blob"),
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
    result = (await _SYNC_OPS[name](svc_all_sources)).model_dump()
    assert result["ok"] is True
    assert result["outcome"] == "ok"
    assert result["items_upserted"] == 3
    assert result["items_deleted"] == 1
    assert result["duration_ms"] == 42
    assert svc_all_sources._sources[name].sync_calls == 1  # type: ignore[attr-defined]


async def test_a_source_named_blob_is_not_a_provider(svc_all_sources: AggregatorService) -> None:
    # Bootstrap splits a legacy "blob" into dropbox/s3/gdrive, so only a fake can carry the name.
    with pytest.raises(ConfigError, match="unknown provider 'blob'"):
        await _SYNC_OPS["blob"](svc_all_sources)


@pytest.mark.parametrize("name", ["github", "todoist", "azure", "notion", "blob"])
async def test_sync_status_routes_through_aggregator(
    svc_all_sources: AggregatorService,
    name: str,
) -> None:
    status = (await _STATUS_OPS[name](svc_all_sources)).model_dump()
    assert status["name"] == name
    assert status["items_total"] == 7
    assert status["error"] is None


@pytest.mark.parametrize("name", ["github", "todoist", "azure", "notion", "blob"])
async def test_sync_raises_when_source_not_configured(
    svc_without_remote_sources: AggregatorService, name: str
) -> None:
    with pytest.raises(NotConfiguredError) as ei:
        await _SYNC_OPS[name](svc_without_remote_sources)
    assert ei.value.source == name
    assert ei.value.status == 400
