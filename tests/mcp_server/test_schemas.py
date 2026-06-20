"""Drift guard for the MCP-tool surface.

Every MCP tool now lives in the unified operation registry. The advertised
list — measured by actually dispatching ``tools/list`` against a built
server — must equal the set of ``@operation`` entries with
``expose_as_mcp_tool=True``. Adding or removing a registered operation
adjusts the expected set automatically; no magic count to bump.
"""

from __future__ import annotations

import asyncio

import pytest
from veloce.contrib.mcp.server import MCPServer

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.server import build_mcp_app
from notesmcp.registry import all_operations, discovery
from tests.core.fake_adapter import FakeAdapter


def _expected_mcp_tool_names() -> frozenset[str]:
    discovery.discover_all()
    return frozenset(op.name for op in all_operations() if op.expose_as_mcp_tool)


@pytest.fixture
def advertised_tools() -> set[str]:
    """Spin up a server with a fake adapter and read the actual tools/list."""

    async def _go() -> set[str]:
        adapter = FakeAdapter()
        await adapter.open()
        await adapter.migrate()
        svc = ItemService(adapter=adapter)
        app = build_mcp_app(svc)
        server = MCPServer(app)
        await server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "drift-guard", "version": "0"},
                },
            }
        )
        await server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        resp = await server.handle_message(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        )
        return {t["name"] for t in resp["result"]["tools"]}

    return asyncio.run(_go())


def test_advertises_exactly_the_registry_mcp_tools(advertised_tools: set[str]) -> None:
    expected = _expected_mcp_tool_names()
    missing = expected - advertised_tools
    extra = advertised_tools - expected
    assert not missing, f"expected tools not advertised: {missing}"
    assert not extra, f"unexpected tools advertised: {extra}"
    assert len(advertised_tools) == len(expected)
