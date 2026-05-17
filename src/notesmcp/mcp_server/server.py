from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.logging_setup import configure_logging
from notesmcp.mcp_server.tools import ToolError, build_tools

logger = logging.getLogger(__name__)


def _to_mcp_error(e: ToolError) -> dict[str, Any]:
    return {"code": e.code, "message": e.message, "details": e.details}


async def _run() -> None:
    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    service = build_service(settings)
    tools = build_tools(service)

    from mcp.server import Server
    from mcp.server.stdio import stdio_server

    server = Server("notesmcp")

    @server.call_tool()  # type: ignore[untyped-decorator]
    async def call_tool(name: str, arguments: dict[str, Any]) -> Any:
        request_id = str(uuid.uuid4())[:8]
        logger.info("tool dispatch", extra={"tool": name, "request_id": request_id})
        try:
            handler = getattr(tools, name, None)
            if handler is None:
                raise ToolError("not_found", f"unknown tool: {name}")
            return handler(**arguments)
        except ToolError as e:
            logger.warning(
                "tool error",
                extra={"tool": name, "request_id": request_id, "code": e.code},
            )
            return {"error": _to_mcp_error(e)}

    async with stdio_server() as (read_stream, write_stream):
        init_opts = server.create_initialization_options()
        await server.run(read_stream, write_stream, init_opts)


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
