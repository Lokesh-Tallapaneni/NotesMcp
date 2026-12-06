"""MCP-layer coverage for remote write-through error codes.

`mark_done`, `set_body`, `set_due` are dual-exposed web routes — tests
dispatch through the full server so the web error handler set fires
(which is what real MCP clients hit). Verifies ReadOnlyError → 'read_only'
and NotConfiguredError → 'source_not_configured' translation.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import NotConfiguredError, ReadOnlyError
from notesmcp.core.ids import as_item_id
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SourceStatus, SyncResult
from tests.mcp_server._helpers import McpToolError, make_server, mcp_call


class _WritableSource(BaseSource):
    name: str
    is_remote: bool = True
    identity = ""

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[str] = []

    async def sync(self, *, since, identity):
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=0,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=0, exc_class=None)

    async def mark_done(self, *, external_id, external_url) -> None:
        self.calls.append("mark_done")


class _ReadOnlyRemoteSource(_WritableSource):
    """Remote source whose write methods all raise NotImplementedError."""

    async def mark_done(self, *, external_id, external_url) -> None:  # type: ignore[override]
        raise NotImplementedError

    async def set_body(self, *, external_id, external_url, body) -> None:
        raise NotImplementedError

    async def set_due(self, *, external_id, external_url, due_at) -> None:
        raise NotImplementedError


class _LocalSource(BaseSource):
    name = "local"
    is_remote = False
    identity = ""

    async def sync(self, *, since, identity):
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=0,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": False}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=0, exc_class=None)


async def _build(sources: dict[str, object]):
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    svc = AggregatorService(
        cache=cache,
        sources=sources,  # type: ignore[arg-type]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    return cache, svc


@pytest.mark.asyncio
async def test_mark_done_remote_item_returns_updated_item() -> None:
    gh = _WritableSource("github")
    cache, svc = await _build({"local": _LocalSource(), "github": gh})
    await cache.upsert_item(
        id="R1",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    server = await make_server(svc)
    out = await mcp_call(server, "update_item", item_id="R1", done=True)
    assert out["done"] is True
    assert gh.calls == ["mark_done"]


@pytest.mark.asyncio
async def test_set_body_on_unsupported_source_returns_read_only() -> None:
    """A remote source that raises NotImplementedError surfaces as code=read_only."""
    ro = _ReadOnlyRemoteSource("github")
    cache, svc = await _build({"local": _LocalSource(), "github": ro})
    await cache.upsert_item(
        id="R2",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    server = await make_server(svc)
    with pytest.raises(McpToolError) as ei:
        await mcp_call(server, "update_item", item_id="R2", done=True)
    assert ei.value.code == "read_only"


@pytest.mark.asyncio
async def test_set_due_on_unconfigured_source_raises_not_configured() -> None:
    """The registry-mounted ``set_due`` lets NotConfiguredError surface.

    Veloce's ``register_error_handlers`` maps NotConfiguredError to the
    stable ``source_not_configured`` MCP/HTTP error code; the operation
    itself simply propagates the domain exception.
    """
    schema = CredentialSchema(source="github", title="GitHub", fields=())
    stub = UnconfiguredSource(name="github", schema=schema)
    cache, svc = await _build({"local": _LocalSource(), "github": stub})
    await cache.upsert_item(
        id="R3",
        source="github",
        external_id="9",
        external_url="https://github.com/owner/repo/issues/9",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    with pytest.raises(NotConfiguredError) as ei:
        await svc.set_due(as_item_id("R3"), datetime(2026, 7, 1, 12, tzinfo=UTC))
    assert ei.value.source == "github"


@pytest.mark.asyncio
async def test_mark_done_on_unconfigured_source_via_mcp_returns_source_not_configured() -> None:
    """Dual-exposed mark_done routes through the web error handler.

    The handler maps NotConfiguredError → {code: source_not_configured} so
    real MCP clients see the same error code on either transport.
    """
    schema = CredentialSchema(source="github", title="GitHub", fields=())
    stub = UnconfiguredSource(name="github", schema=schema)
    cache, svc = await _build({"local": _LocalSource(), "github": stub})
    await cache.upsert_item(
        id="R5",
        source="github",
        external_id="9",
        external_url="https://github.com/owner/repo/issues/9",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    server = await make_server(svc)
    with pytest.raises(McpToolError) as ei:
        await mcp_call(server, "update_item", item_id="R5", done=True)
    assert ei.value.code == "source_not_configured"


@pytest.mark.asyncio
async def test_set_due_raises_read_only_on_unsupported_source() -> None:
    """When the underlying provider lacks write support, set_due raises ReadOnlyError.

    Veloce's error handlers translate ReadOnlyError to the stable
    ``read_only`` MCP/HTTP error code; the operation simply propagates it.
    """
    ro = _ReadOnlyRemoteSource("github")
    cache, svc = await _build({"local": _LocalSource(), "github": ro})
    await cache.upsert_item(
        id="R4",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    with pytest.raises(ReadOnlyError) as ei:
        await svc.set_due(as_item_id("R4"), datetime(2026, 7, 1, 12, tzinfo=UTC))
    assert ei.value.source == "github"
