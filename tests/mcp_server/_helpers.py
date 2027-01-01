"""Shared helpers for MCP-server test files.

After the dual-expose refactor, seven MCP tools (item CRUD) live on web
routes rather than on the `Tools` class. Tests for those tool names go
through the wire (`MCPServer.handle_message`); tests for the remaining
27 still call `Tools` methods directly. These helpers keep both styles
short.
"""

from __future__ import annotations

import json
from typing import Any

from veloce.contrib.mcp.server import MCPServer

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.app import create_app
from notesmcp.web.serialization import serialize_item
from tests.databases import make_cache


async def make_service(clock: Any = None) -> AggregatorService:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    kwargs: dict[str, Any] = {"clock": clock} if clock else {}
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store, **kwargs
    )


async def make_server(svc: AggregatorService) -> MCPServer:
    """Build an MCPServer driving the production app and complete the handshake."""
    app = create_app(service=svc)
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


class McpToolError(Exception):
    """Raised by `mcp_call` when a tool returns `isError: true`."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


_call_id = 0


async def mcp_call(server: MCPServer, tool: str, **arguments: Any) -> Any:
    """Dispatch tools/call and return the parsed JSON result.

    Raises McpToolError if the tool returned an error result. Errors come
    back either as JSON-RPC `error` (transport-level) or `isError: true`
    with a serialised `{code, message, details}` JSON body in content[0].
    """
    global _call_id
    _call_id += 1
    resp = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": _call_id,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )
    if "error" in resp:
        err = resp["error"]
        raise McpToolError(str(err.get("code")), err.get("message", ""))
    result = resp["result"]
    content = result.get("content") or []
    text = content[0]["text"] if content else "{}"
    payload = json.loads(text)
    if result.get("isError"):
        raise McpToolError(
            payload.get("code", "unknown"), payload.get("message", ""), payload.get("details")
        )
    return payload


async def mcp_raw(server: MCPServer, tool: str, **arguments: Any) -> dict[str, Any]:
    """The tool's result as sent, for an answer that is not JSON text."""
    resp = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )
    result: dict[str, Any] = resp["result"] if "result" in resp else resp["error"]
    return result


async def list_tool_names(server: MCPServer) -> set[str]:
    """Return the set of tool names the server advertises via tools/list."""
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 999, "method": "tools/list", "params": {}}
    )
    return {t["name"] for t in resp["result"]["tools"]}


async def add_item_via_service(
    svc: AggregatorService,
    *,
    title: str | None = None,
    body: str | None = None,
    project_id: str | None = None,
    tags: list[str] | None = None,
    is_task: bool = False,
) -> dict[str, Any]:
    """Create an item directly through the service, return its serialised dict."""
    item = await svc.add_item(
        title=title,
        body=body,
        project_id=project_id,  # type: ignore[arg-type]
        tags=list(tags or ()),
        is_task=is_task,
    )
    # serialize_item returns an ItemResponse pydantic model — dump to a plain
    # dict so tests can index with `payload["id"]` per the ``-> dict[str, Any]``
    # annotation above. The response-model migration made serialize_item
    # return a BaseModel; this shim keeps the helper's contract honest.
    return serialize_item(item).model_dump()


__all__ = [
    "McpToolError",
    "add_item_via_service",
    "make_server",
    "make_service",
    "mcp_call",
]
