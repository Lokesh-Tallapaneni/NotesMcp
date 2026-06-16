from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from veloce import Veloce

from notesmcp.aggregator.service import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.logging_setup import configure_logging
from notesmcp.mcp_server.schemas import TOOL_DESCRIPTIONS
from notesmcp.mcp_server.tools import ToolError, build_tools
from notesmcp.web.app import register_api_routes
from notesmcp.web.errors import register_error_handlers

WriteService = ItemService | AggregatorService

logger = logging.getLogger(__name__)


def _error_payload(e: ToolError) -> dict[str, Any]:
    return {"error": {"code": e.code, "message": e.message, "details": e.details}}


def _wrap_handler(name: str, handler: Any) -> Any:
    """Wrap a Tools method so ToolError is returned as a JSON-RPC error payload.

    Veloce dispatches the call and validates arguments against the auto-derived
    schema; we only need to translate domain ToolErrors into the same payload
    shape the previous mcp-SDK server emitted, so clients see no behavior change.
    """

    async def _call(**arguments: Any) -> Any:
        request_id = uuid.uuid4().hex[:8]
        # DEBUG-level on Windows: stdio clients have a small (~4KB) stderr pipe
        # buffer. INFO per-call would fill it and deadlock after ~22 calls.
        logger.debug("tool dispatch", extra={"tool": name, "request_id": request_id})
        try:
            return await handler(**arguments)
        except ToolError as e:
            logger.warning(
                "tool error",
                extra={"tool": name, "request_id": request_id, "code": e.code},
            )
            return _error_payload(e)

    _call.__name__ = name
    _call.__doc__ = TOOL_DESCRIPTIONS[name]
    # Forward the wrapped handler's signature so Veloce's schema derivation
    # sees the real parameter types, not (**arguments).
    import inspect

    _call.__signature__ = inspect.signature(handler)  # type: ignore[attr-defined]
    return _call


def build_mcp_app(service: WriteService, tools: Any) -> Veloce:
    """Build the Veloce app exposing all 52 MCP tools.

    Ten come from the dual-exposed web API routes (item CRUD + links);
    the remaining 42 come from Tools-class methods registered via
    `app.mcp_tool`. The same error-handler set the web app uses is
    registered so domain ToolErrors and core exceptions translate into
    `isError: true` MCP results consistently across both transports.
    """
    app = Veloce(title="notesmcp")
    register_error_handlers(app)
    register_api_routes(app, service)
    for name, description in TOOL_DESCRIPTIONS.items():
        handler = getattr(tools, name)
        app.mcp_tool(description)(_wrap_handler(name, handler))
    return app


async def _run() -> None:
    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    service = await build_service(settings)
    if isinstance(service, AggregatorService):
        service.start_background_sync()
    tools = build_tools(service)
    app = build_mcp_app(service, tools)
    try:
        await app.mount_mcp(transport="stdio")
    finally:
        if isinstance(service, AggregatorService):
            await service.stop_background_sync()


def main() -> None:
    # Postgres on Windows is unsupported for the MCP stdio server: psycopg3
    # async requires SelectorEventLoop, while Veloce's stdio reader needs
    # ProactorEventLoop (the default on Windows). SQLite works everywhere.
    asyncio.run(_run())


if __name__ == "__main__":
    main()
