"""Wire-level coverage for the `source` filter on find_items."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.mcp_server.server import build_mcp_app
from notesmcp.mcp_server.tools import build_tools
from tests.mcp_server._helpers import mcp_call

pytestmark = pytest.mark.asyncio


async def _build_server_with_mixed_sources():
    """An AggregatorService over a UnifiedCache pre-seeded with local + remote rows."""
    from veloce.contrib.mcp.server import MCPServer

    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    now = datetime.now(UTC)
    await cache.upsert_item(
        id="01LOCALAAAAAAAAAAAAAAAAAA",
        source="local",
        external_id=None,
        title="local-task",
        is_task=True,
        created_at=now,
        updated_at=now,
    )
    await cache.upsert_item(
        id="01REMOTEBBBBBBBBBBBBBBBBB",
        source="github",
        external_id="gh-1",
        title="github-task",
        is_task=True,
        created_at=now,
        updated_at=now,
    )
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    app = build_mcp_app(svc, build_tools(svc))
    server = MCPServer(app)
    await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "tests", "version": "0"},
            },
        }
    )
    await server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
    return server


async def test_find_items_supports_source_filter() -> None:
    server = await _build_server_with_mixed_sources()
    out = await mcp_call(server, "find_items", source="local", limit=100)
    titles = {i["title"] for i in out["items"]}
    assert "local-task" in titles
    assert "github-task" not in titles


async def test_find_items_default_source_returns_all() -> None:
    server = await _build_server_with_mixed_sources()
    out = await mcp_call(server, "find_items", limit=100)
    titles = {i["title"] for i in out["items"]}
    assert "local-task" in titles
    assert "github-task" in titles


async def test_search_tool_accepts_source_kwarg() -> None:
    server = await _build_server_with_mixed_sources()
    # Both 'local-task' and 'github-task' titles match the query 'task'.
    gh_only = await mcp_call(server, "search", text="task", source="github")
    titles = {i["title"] for i in gh_only["items"]}
    assert titles == {"github-task"}


async def test_search_tool_default_returns_all() -> None:
    server = await _build_server_with_mixed_sources()
    all_hits = await mcp_call(server, "search", text="task")
    titles = {i["title"] for i in all_hits["items"]}
    assert titles == {"local-task", "github-task"}
