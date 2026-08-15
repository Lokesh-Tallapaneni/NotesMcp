"""Single entry point for both the stdio MCP subprocess and the web app.

Two console scripts declared in ``pyproject.toml`` both live here:

    notesmcp              # stdio MCP subprocess  (default — matches how
                          # desktop MCP clients (Claude Desktop, Cursor)
                          # spawn a child and pipe JSON-RPC through it)
    notesmcp --web        # same binary, full web app (uvicorn + dashboard
                          # + /mcp HTTP endpoint + WebSocket + SSE)
    notesmcp-web          # sugar for `notesmcp --web` (kept as a separate
                          # console script for supervisord / systemd unit
                          # files that don't want to argv-parse).

The two modes share ``build_service`` and ``mount_all`` — every operation is
registered identically on both surfaces. The only differences are the
transport (stdio pipe vs uvicorn HTTP), the web-only routes/middleware, and
the asyncio event-loop policy on Windows (Proactor for stdio, Selector for
uvicorn+psycopg3).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence

from notesmcp.aggregator.service import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.logging_setup import configure_logging
from notesmcp.mcp_server.server import build_mcp_app
from notesmcp.web.app import create_app

logger = logging.getLogger(__name__)


def main(argv: Sequence[str] | None = None) -> None:
    """Dispatch to stdio (default) or web mode based on ``--web``."""
    parser = argparse.ArgumentParser(
        prog="notesmcp",
        description=(
            "NotesMCP — multi-source item aggregator. Default mode is the "
            "stdio MCP subprocess (spawned by desktop MCP clients). "
            "Pass --web to run the full web application instead."
        ),
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Run the full web app (uvicorn + dashboard + /mcp HTTP + WebSocket + SSE).",
    )
    args = parser.parse_args(argv)
    if args.web:
        _run_web()
    else:
        _run_stdio()


def main_web() -> None:
    """Console-script alias — ``notesmcp-web`` always runs the web app."""
    _run_web()


# --- stdio mode -----------------------------------------------------------


def _run_stdio() -> None:
    """Start the stdio MCP subprocess.

    On Windows keeps the default Proactor event loop — stdin reader needs it.
    Postgres async requires Selector, so Postgres is unsupported here on
    Windows; use --web (which flips to Selector) if you need Postgres on
    Windows.
    """
    asyncio.run(_stdio_async())


async def _stdio_async() -> None:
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


# --- web mode -------------------------------------------------------------


def _run_web() -> None:
    """Start the full web application.

    On Windows flips the event loop to Selector so psycopg3 async works. The
    stdio reader is not used in this mode, so losing Proactor is fine.
    """
    import uvicorn

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    async def _serve() -> None:
        # Build adapter + service inside the running event loop so
        # aiosqlite/psycopg connections are tied to the loop that will
        # actually drive them. Veloce is ASGI-compatible; uvicorn drives it
        # the same way it drives FastAPI/Starlette.
        service, master_key = await build_service(settings)
        if isinstance(service, AggregatorService):
            service.start_background_sync()
        app = create_app(service=service, settings=settings, master_key=master_key)
        # SINGLE-PROCESS REQUIREMENT: the webhook replay cache, SSE
        # subscriber registry, and agent WakeRegistry are process-local.
        # Running multiple workers would silently break replay protection,
        # SSE fan-out, and agent wake-ups. workers=1 is pinned here; anyone
        # bypassing this entrypoint (uvicorn CLI, PM2 cluster mode) must
        # keep a single process — see README "Deployment".
        config = uvicorn.Config(
            app,
            host=settings.web_host,
            port=settings.web_port,
            log_config=None,
            workers=1,
        )
        logger.info("single_process_mode", extra={"reason": "in-process state registries"})
        await uvicorn.Server(config).serve()

    asyncio.run(_serve())


__all__ = ["main", "main_web"]
