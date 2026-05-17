from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.logging_setup import configure_logging
from notesmcp.mcp_server.schemas import tool_catalog
from notesmcp.mcp_server.tools import ToolError, build_tools

logger = logging.getLogger(__name__)


def _error_payload(e: ToolError) -> dict[str, Any]:
    return {"error": {"code": e.code, "message": e.message, "details": e.details}}


async def _run() -> None:
    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    service = await build_service(settings)
    tools = build_tools(service)

    from mcp import types
    from mcp.server import Server
    from mcp.server.stdio import stdio_server

    server: Server = Server("notesmcp")
    catalog = tool_catalog()

    @server.list_tools()  # type: ignore[no-untyped-call,untyped-decorator]
    async def list_tools() -> list[types.Tool]:
        return catalog

    # SDK validates arguments against inputSchema before reaching us.
    @server.call_tool()  # type: ignore[untyped-decorator]
    async def call_tool(name: str, arguments: dict[str, Any]) -> Any:
        request_id = uuid.uuid4().hex[:8]
        # DEBUG: stdio clients on Windows can have small (~4KB) stderr pipe
        # buffers. Logging every tool dispatch at INFO will fill the pipe and
        # block the server after ~22 calls. Lifecycle events stay at INFO.
        logger.debug("tool dispatch", extra={"tool": name, "request_id": request_id})
        handler = getattr(tools, name, None)
        if handler is None or name.startswith("_"):
            return _error_payload(ToolError("not_found", f"unknown tool: {name}"))
        try:
            return await handler(**arguments)
        except ToolError as e:
            logger.warning(
                "tool error",
                extra={"tool": name, "request_id": request_id, "code": e.code},
            )
            return _error_payload(e)

    async with stdio_server() as (read_stream, write_stream):
        init_opts = server.create_initialization_options()
        await server.run(read_stream, write_stream, init_opts)


def main() -> None:
    # Note on Windows: psycopg3 async requires SelectorEventLoop, but the MCP
    # SDK's stdio_server (which reads from sys.stdin via anyio) requires
    # ProactorEventLoop. The two are mutually exclusive. As a result, the
    # Postgres backend is NOT supported on Windows when using the stdio MCP
    # server — Postgres works fine on Linux/macOS, and SQLite works everywhere.
    # Documented in README.
    asyncio.run(_run())


if __name__ == "__main__":
    main()
