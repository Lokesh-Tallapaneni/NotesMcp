"""Wire-level coverage for the dual-exposed `add_item` MCP tool."""

from __future__ import annotations

import pytest

from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call


async def test_add_item_tool_creates_and_returns() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "add_item", title="x")
    assert out["title"] == "x"
    assert "id" in out
    assert out["is_task"] is False


async def test_add_item_tool_with_is_task() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "add_item", title="t", is_task=True)
    assert out["is_task"] is True


async def test_add_item_tool_validation_error_maps_to_code() -> None:
    svc = await make_service()
    server = await make_server(svc)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "add_item", title="x" * 500)
    assert ctx.value.code == "validation"
