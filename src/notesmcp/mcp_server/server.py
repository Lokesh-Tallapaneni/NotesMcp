from __future__ import annotations

import asyncio
import logging

from veloce import Veloce

from notesmcp.aggregator.service import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.logging_setup import configure_logging
from notesmcp.registry import mount_all
from notesmcp.web.errors import register_error_handlers

WriteService = ItemService | AggregatorService

logger = logging.getLogger(__name__)


def build_mcp_app(service: WriteService) -> Veloce:
    """Build the Veloce app exposing every registered MCP tool.

    All operations flow through ``mount_all``, which registers each
    ``@operation`` as a route and/or MCP tool. The same error handlers the
    web app uses translate domain errors into ``isError: true`` MCP results.
    """
    app = Veloce(title="notesmcp")
    # Wake registry for agent_recv waiters — single instance shared across
    # concurrent stdio tool calls. Stdio is one client at a time but each
    # client may still issue concurrent tool calls; the registry keeps the
    # wake event semantics correct.
    from notesmcp.agents.mcp_instructions import apply as _apply_mcp_instructions
    from notesmcp.agents.wake_registry import WakeRegistry as _WakeRegistry

    app.state.wake_registry = _WakeRegistry()
    _apply_mcp_instructions()
    register_error_handlers(app)
    mount_all(app, service)
    return app


async def _run() -> None:
    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    service, _master_key = await build_service(settings)
    if isinstance(service, AggregatorService):
        service.start_background_sync()
    app = build_mcp_app(service)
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
