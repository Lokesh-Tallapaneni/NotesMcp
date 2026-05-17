"""End-to-end MCP protocol smoke. Drives the in-process Server with a memory
stream pair to verify tools/list returns the catalog and tools/call dispatches."""

from __future__ import annotations

import asyncio
from typing import Any

import anyio
from mcp import types
from mcp.server import Server
from mcp.shared.message import SessionMessage

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.schemas import tool_catalog
from notesmcp.mcp_server.tools import build_tools
from tests.core.fake_adapter import FakeAdapter


def _build_server() -> Server:
    svc = ItemService(adapter=FakeAdapter())
    tools = build_tools(svc)
    server: Server = Server("notesmcp-test")
    catalog = tool_catalog()

    @server.list_tools()
    async def _list() -> list[types.Tool]:
        return catalog

    @server.call_tool()
    async def _call(name: str, arguments: dict[str, Any]) -> Any:
        handler = getattr(tools, name, None)
        assert handler is not None and not name.startswith("_")
        return await handler(**arguments)

    return server


async def _run_session(reqs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Open in-memory streams, run the server, send requests, collect responses."""
    server = _build_server()
    make_stream = anyio.create_memory_object_stream[SessionMessage]
    client_to_server_send, client_to_server_recv = make_stream(10)
    server_to_client_send, server_to_client_recv = make_stream(10)

    init_opts = server.create_initialization_options()
    responses: list[dict[str, Any]] = []

    async def run_server() -> None:
        await server.run(client_to_server_recv, server_to_client_send, init_opts)

    async def driver() -> None:
        # Send all requests
        for req in reqs:
            msg = types.JSONRPCMessage.model_validate(req)
            await client_to_server_send.send(SessionMessage(message=msg))
        # Read responses (one per request that has an id; notifications produce none)
        n_expected = sum(1 for r in reqs if "id" in r)
        for _ in range(n_expected):
            msg = await server_to_client_recv.receive()
            responses.append(msg.message.model_dump(exclude_none=True))
        # Close streams to signal server shutdown
        await client_to_server_send.aclose()

    async with anyio.create_task_group() as tg:
        tg.start_soon(run_server)
        tg.start_soon(driver)

    return responses


def _drive(reqs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return asyncio.run(_run_session(reqs))


_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
_INITED = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def test_initialize_handshake() -> None:
    [resp] = _drive([_INIT])
    assert resp["id"] == 1
    assert resp["result"]["serverInfo"]["name"] == "notesmcp-test"


def test_tools_list_returns_catalog() -> None:
    reqs = [_INIT, _INITED, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    resps = _drive(reqs)
    listing = next(r for r in resps if r.get("id") == 2)
    names = {t["name"] for t in listing["result"]["tools"]}
    expected = {t.name for t in tool_catalog()}
    assert names == expected
    assert len(names) >= 23  # sanity floor


def test_tools_call_add_item_returns_item() -> None:
    reqs = [
        _INIT,
        _INITED,
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "add_item", "arguments": {"title": "hello", "is_task": True}},
        },
    ]
    resps = _drive(reqs)
    call_resp = next(r for r in resps if r.get("id") == 3)
    structured = call_resp["result"].get("structuredContent")
    assert structured is not None, f"no structuredContent in {call_resp['result']}"
    assert structured["title"] == "hello"
    assert structured["is_task"] is True


def test_tools_call_input_validation_rejects_bad_args() -> None:
    # add_item declares additionalProperties=false, so an unknown field is rejected by the SDK.
    reqs = [
        _INIT,
        _INITED,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "add_item", "arguments": {"title": "x", "bogus": True}},
        },
    ]
    resps = _drive(reqs)
    bad = next(r for r in resps if r.get("id") == 4)
    # SDK returns either an error or a CallToolResult with isError=true; accept both.
    has_error = "error" in bad
    is_error_result = bad.get("result", {}).get("isError") is True
    assert has_error or is_error_result, f"expected error response, got {bad}"
