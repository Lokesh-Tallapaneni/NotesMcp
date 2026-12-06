"""Wire-level coverage for the dual-exposed `add_item` MCP tool."""

from __future__ import annotations

import pytest

from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call


async def test_add_item_tool_creates_and_returns() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "create_item", title="x")
    assert out["title"] == "x"
    assert "id" in out
    assert out["is_task"] is False


async def test_add_item_tool_with_is_task() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "create_item", title="t", is_task=True)
    assert out["is_task"] is True


async def test_add_item_tool_validation_error_maps_to_code() -> None:
    svc = await make_service()
    server = await make_server(svc)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "create_item", title="x" * 500)
    assert ctx.value.code == "validation"


async def test_add_item_tool_sets_the_priority_in_the_same_call() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "create_item", title="t", is_task=True, priority="high")
    assert (await svc.cache.get_priorities([out["id"]])) == {out["id"]: "high"}


@pytest.mark.parametrize("bad", ["", "critical", "URGENT", "none"])
async def test_add_item_tool_refuses_an_invalid_priority_and_creates_nothing(bad: str) -> None:
    svc = await make_service()
    server = await make_server(svc)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "create_item", title="t", priority=bad)
    assert ctx.value.code == "validation"
    assert await svc.cache.count_items() == 0


async def test_add_item_tool_replays_the_priority_with_the_same_key() -> None:
    svc = await make_service()
    server = await make_server(svc)
    first = await mcp_call(server, "create_item", title="t", priority="low", idempotency_key="k")
    again = await mcp_call(server, "create_item", title="t", priority="low", idempotency_key="k")
    assert again["id"] == first["id"]
    assert await svc.cache.count_items() == 1


async def test_add_item_tool_conflicts_when_the_key_comes_with_another_priority() -> None:
    svc = await make_service()
    server = await make_server(svc)
    await mcp_call(server, "create_item", title="t", priority="low", idempotency_key="k")
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "create_item", title="t", priority="high", idempotency_key="k")
    assert ctx.value.code == "conflict"


async def test_add_item_tool_still_refuses_unknown_arguments() -> None:
    svc = await make_service()
    server = await make_server(svc)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "create_item", title="t", urgency="high")
    assert ctx.value.code == "validation"
