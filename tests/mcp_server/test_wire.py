"""End-to-end MCP protocol smoke against the Veloce MCP server.

Veloce's MCPServer exposes `handle_message(dict) -> dict | None` which is the
single dispatch entrypoint every transport uses — driving it directly lets us
verify tools/list and tools/call without any stdio or HTTP setup.
"""

from __future__ import annotations

import asyncio
from typing import Any

from veloce.contrib.mcp.server import MCPServer

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.schemas import TOOL_DESCRIPTIONS
from notesmcp.mcp_server.server import build_mcp_app
from notesmcp.mcp_server.tools import build_tools
from tests.core.fake_adapter import FakeAdapter


async def _new_server() -> MCPServer:
    adapter = FakeAdapter()
    await adapter.open()
    await adapter.migrate()
    svc = ItemService(adapter=adapter)
    tools = build_tools(svc)
    app = build_mcp_app(svc, tools)
    return MCPServer(app)


async def _drive(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    server = await _new_server()
    responses: list[dict[str, Any]] = []
    for msg in messages:
        resp = await server.handle_message(msg)
        if resp is not None:
            responses.append(resp)
    return responses


def _run(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return asyncio.run(_drive(messages))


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
    [resp] = _run([_INIT])
    assert resp["id"] == 1
    assert "result" in resp
    assert resp["result"]["serverInfo"]["name"]


def test_tools_list_returns_every_registered_tool() -> None:
    resps = _run(
        [
            _INIT,
            _INITED,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
    )
    listing = next(r for r in resps if r.get("id") == 2)
    names = {t["name"] for t in listing["result"]["tools"]}
    # 42 Tools-class methods + 10 dual-exposed web API routes = 52.
    dual_exposed = {
        "add_item",
        "archive_item",
        "get_item",
        "link_items",
        "list_links",
        "mark_done",
        "mark_undone",
        "set_body",
        "snooze",
        "unlink_items",
    }
    assert names == set(TOOL_DESCRIPTIONS) | dual_exposed
    assert len(names) == 52


def test_tools_call_add_item_returns_item() -> None:
    import json

    resps = _run(
        [
            _INIT,
            _INITED,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "add_item",
                    "arguments": {"title": "hello", "is_task": True},
                },
            },
        ]
    )
    call_resp = next(r for r in resps if r.get("id") == 3)
    result = call_resp.get("result", {})
    # Veloce returns the tool result as content: [{type: text, text: <json>}].
    # Both content and structuredContent are valid MCP shapes — accept either.
    payload = result.get("structuredContent")
    if payload is None:
        content = result.get("content") or []
        assert content, f"no content in {result}"
        payload = json.loads(content[0]["text"])
    assert payload["title"] == "hello"
    assert payload["is_task"] is True


def test_tools_call_unknown_tool_returns_error() -> None:
    resps = _run(
        [
            _INIT,
            _INITED,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "definitely_not_a_tool", "arguments": {}},
            },
        ]
    )
    bad = next(r for r in resps if r.get("id") == 4)
    has_error = "error" in bad
    is_error_result = bad.get("result", {}).get("isError") is True
    assert has_error or is_error_result, f"expected error response, got {bad}"
