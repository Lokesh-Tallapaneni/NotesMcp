"""Regression tests for per-source sync tools when wired through AggregatorService.

Task 13b flipped build_service to return AggregatorService, but the per-source
sync tools previously dereferenced svc._adapter. These tests pin the routed
behavior in: tools.<backend>_sync() must invoke AggregatorService.sync_source(name)
and tools.<backend>_sync_status() must read the source's status, instead of
returning AdapterError on the aggregator code path.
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
from notesmcp.credentials.store import CredentialStore
from notesmcp.mcp_server.tools import ToolError, Tools, build_tools

pytestmark = pytest.mark.asyncio


class _NoopSource:
    """SourceProvider test double for sync routing tests."""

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


@pytest_asyncio.fixture
async def tools_for_all_sources(tmp_path) -> AsyncIterator[tuple[Tools, AggregatorService]]:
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
        yield build_tools(svc), svc
    finally:
        await cache.close()


@pytest_asyncio.fixture
async def tools_without_remote_sources(tmp_path) -> AsyncIterator[Tools]:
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
        yield build_tools(svc)
    finally:
        await cache.close()


@pytest.mark.parametrize(
    "sync_attr,name",
    [
        ("github_sync", "github"),
        ("todoist_sync", "todoist"),
        ("azure_sync", "azure"),
        ("notion_sync", "notion"),
        ("blob_sync", "blob"),
    ],
)
async def test_sync_routes_through_aggregator(
    tools_for_all_sources: tuple[Tools, AggregatorService],
    sync_attr: str,
    name: str,
) -> None:
    tools, svc = tools_for_all_sources
    result = await getattr(tools, sync_attr)()
    assert result["ok"] is True
    assert result["outcome"] == "ok"
    assert result["items_upserted"] == 3
    assert result["items_deleted"] == 1
    assert result["duration_ms"] == 42
    assert svc._sources[name].sync_calls == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "status_attr,name",
    [
        ("github_sync_status", "github"),
        ("todoist_sync_status", "todoist"),
        ("azure_sync_status", "azure"),
        ("notion_sync_status", "notion"),
        ("blob_sync_status", "blob"),
    ],
)
async def test_sync_status_routes_through_aggregator(
    tools_for_all_sources: tuple[Tools, AggregatorService],
    status_attr: str,
    name: str,
) -> None:
    tools, _ = tools_for_all_sources
    status = await getattr(tools, status_attr)()
    assert status["name"] == name
    assert status["items_cached"] == 7
    assert status["last_error"] is None


@pytest.mark.parametrize(
    "sync_attr,name",
    [
        ("github_sync", "github"),
        ("todoist_sync", "todoist"),
        ("azure_sync", "azure"),
        ("notion_sync", "notion"),
        ("blob_sync", "blob"),
    ],
)
async def test_sync_raises_when_source_not_configured(
    tools_without_remote_sources: Tools, sync_attr: str, name: str
) -> None:
    with pytest.raises(ToolError) as ei:
        await getattr(tools_without_remote_sources, sync_attr)()
    assert ei.value.code == "adapter_error"
    assert ei.value.details.get("backend") == name
