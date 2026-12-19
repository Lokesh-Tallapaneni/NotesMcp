"""A stdio session acts as NOTESMCP_API_KEY when set, else as a per-process write agent."""

from __future__ import annotations

import pytest
from veloce.contrib.mcp.server import MCPServer

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError, HeldByRuleError
from notesmcp.mcp_surface import stdio_identity
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import current_actor
from notesmcp.web.app import create_app
from tests.mcp_server._helpers import McpToolError, make_service, mcp_call


async def _initialized(server: MCPServer) -> MCPServer:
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


async def test_without_a_key_the_session_is_a_write_agent_with_its_own_prefix() -> None:
    svc = await make_service()
    app = create_app(service=svc)
    with await stdio_identity(app, svc.cache, Settings(api_key=None)):
        first = current_actor()
    with await stdio_identity(app, svc.cache, Settings(api_key=None)):
        second = current_actor()
    assert first is not None and second is not None
    assert first.prefix.startswith("stdio-") and first.prefix != second.prefix
    assert (first.scope, first.kind) == ("write", "agent")


async def test_a_keyless_session_is_held_by_agent_rules() -> None:
    svc = await make_service()
    app = create_app(service=svc)
    item = await svc.add_item(title="keep", is_task=True)
    await svc.cache.agents.set_agent_rule("hold_deletes", True)
    with await stdio_identity(app, svc.cache, Settings(api_key=None)):
        with pytest.raises(HeldByRuleError):
            await svc.archive_item(item.id)
        server = await _initialized(MCPServer(app))
        me = await mcp_call(server, "get_current_agent")
    assert me["prefix"].startswith("stdio-") and me["kind"] == "agent"


async def test_with_a_key_the_session_is_that_key() -> None:
    svc = await make_service()
    minted = await ak.mint(svc.cache, label="reader", scope="read")
    app = create_app(service=svc)
    with await stdio_identity(app, svc.cache, Settings(api_key=minted.token)):
        server = await _initialized(MCPServer(app))
        me = await mcp_call(server, "get_current_agent")
        with pytest.raises(McpToolError) as ctx:
            await mcp_call(server, "create_item", title="x")
    assert me["prefix"] == minted.prefix and me["scope"] == "read"
    assert ctx.value.code == "insufficient_scope"


async def test_an_invalid_key_stops_the_session_at_start() -> None:
    svc = await make_service()
    app = create_app(service=svc)
    with pytest.raises(ConfigError):
        await stdio_identity(app, svc.cache, Settings(api_key="nmcp_nope.nope"))


async def test_a_key_revoked_mid_session_is_refused_on_the_next_call() -> None:
    svc = await make_service()
    minted = await ak.mint(svc.cache, label="writer", scope="write")
    app = create_app(service=svc)
    with await stdio_identity(app, svc.cache, Settings(api_key=minted.token)):
        server = await _initialized(MCPServer(app))
        await mcp_call(server, "create_item", title="before")
        await ak.revoke(svc.cache, prefix=minted.prefix)
        with pytest.raises(McpToolError) as ctx:
            await mcp_call(server, "create_item", title="after")
    assert ctx.value.code == "invalid_api_key"
