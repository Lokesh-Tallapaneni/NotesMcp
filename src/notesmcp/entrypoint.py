"""Single console entry point — one binary, three modes selected by flag.

The only entry declared in ``pyproject.toml`` is ``notesmcp``. Modes:

    notesmcp                # stdio MCP subprocess (default — matches how
                            # desktop MCP clients spawn a child and pipe
                            # JSON-RPC through it)
    notesmcp --web          # full web app (uvicorn + dashboard + /mcp HTTP
                            # + WebSocket + SSE)
    notesmcp --doctor       # print resolved settings + run migrations,
                            # exit. No server.

All three modes share ``build_service`` and ``mount_all`` — every operation
is registered identically on the surfaces that expose it. The differences
between modes are only: transport (stdio pipe vs uvicorn HTTP vs none),
the web-only routes/middleware, and the asyncio event-loop policy on
Windows (Proactor for stdio, Selector for uvicorn+psycopg3).

**Companion**: ``notesmcp.bootstrap`` owns the aggregator wiring
(``build_service``); this file owns process-
level concerns (event-loop policy, transport, argparse). Startup work
splits along that seam — anything mode-agnostic goes in ``bootstrap``,
anything mode-specific stays here.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import uvicorn

from notesmcp.aggregator import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError, NotesMCPError
from notesmcp.logging_setup import configure_logging
from notesmcp.mcp_surface import http_mcp_options, mcp_mount_options, stdio_identity
from notesmcp.registry import lookup
from notesmcp.security.startup import check_bind_safety
from notesmcp.security.trust import TrustPolicy
from notesmcp.web.app import create_app

logger = logging.getLogger(__name__)

# Hard ceiling for draining connections on SIGTERM/SIGINT. Open SSE streams and receive_messages
# long-polls are closed by the app first; this bounds anything that still lingers.
SHUTDOWN_TIMEOUT_SECS = 10
_KEEP_ALIVE_SECS = 20
_MAX_CONCURRENT_CONNECTIONS = 512


def _positive_days(raw: str) -> int:
    days = int(raw)
    if days < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return days


def main(argv: Sequence[str] | None = None) -> None:
    """Dispatch to stdio (default), web, or doctor based on flags."""
    parser = argparse.ArgumentParser(
        prog="notesmcp",
        description=(
            "NotesMCP — multi-source item aggregator. Default is the stdio "
            "MCP subprocess (what desktop MCP clients spawn). --web boots "
            "the full web app; --doctor prints settings + runs migrations "
            "and exits."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--web",
        action="store_true",
        help="Run the full web app (uvicorn + dashboard + /mcp HTTP + WebSocket + SSE).",
    )
    mode.add_argument(
        "--mint-key",
        metavar="LABEL",
        help="Mint an API key with this label, print it once, then exit (no server).",
    )
    mode.add_argument(
        "--backup",
        metavar="DEST",
        help="Write a consistent online copy of the database to DEST (a new file), then exit.",
    )
    mode.add_argument(
        "--reset-password",
        action="store_true",
        help="Clear the sign-in password so the master key signs in again, then exit.",
    )
    mode.add_argument(
        "--reindex",
        action="store_true",
        help="Rebuild and optimize the full-text search index, then exit.",
    )
    mode.add_argument(
        "--doctor",
        action="store_true",
        help="Print resolved settings (redacted) + run migrations, then exit.",
    )
    parser.add_argument(
        "--scope",
        choices=("read", "write", "admin"),
        default="write",
        help="Scope for --mint-key (default: write).",
    )
    parser.add_argument(
        "--kind",
        choices=("agent", "person"),
        default="agent",
        help=(
            "Kind for --mint-key: agent (an AI tool; its changes wait for your review) or "
            "person (an app you use yourself; changes apply directly). Default: agent."
        ),
    )
    parser.add_argument(
        "--expires-days",
        type=_positive_days,
        default=None,
        help="Make the --mint-key key expire after this many days (at least 1).",
    )
    args = parser.parse_args(argv)
    try:
        # First, so a provider plugin that fails to load is reported like any config error.
        lookup.load()
        _dispatch(args)
    except NotesMCPError as exc:
        # A typed error is an ordinary mistake (a config, a path): one line, no traceback.
        raise SystemExit(f"error: {exc}") from exc


def _dispatch(args: argparse.Namespace) -> None:
    if args.mint_key:
        _run_mint_key(args.mint_key, args.scope, args.expires_days, args.kind)
    elif args.backup:
        dest = Path(args.backup).expanduser().resolve()
        _run_with_cache(lambda cache: cache.backup_to(dest))
        print(f"backup written to {dest}")
        print(
            "master.key is not in this backup: keep a copy of it separately, or the credentials "
            "saved for sources cannot be read from a restored copy."
        )
    elif args.reset_password:
        _run_with_cache(_clear_password)
        print("sign-in password cleared; the master key signs in again")
    elif args.reindex:
        _run_with_cache(_reindex)
        print("search index rebuilt")
    elif args.doctor:
        _run_doctor()
    elif args.web:
        _run_web()
    else:
        _run_stdio()


# --- stdio mode -----------------------------------------------------------


def _run_stdio() -> None:
    """Start the stdio MCP subprocess.

    On Windows keeps the default Proactor event loop — stdin reader needs it.
    Postgres async requires Selector, so Postgres is unsupported here on
    Windows; use ``--web`` (which flips to Selector) if you need Postgres
    on Windows.
    """
    asyncio.run(_stdio_async())


def maybe_start_stdio_sync(service: AggregatorService, settings: Settings) -> None:
    """Start the background sync loop for a stdio session unless a central server owns syncing.

    Every stdio session shares one SQLite file; with several sessions (or devices pointing at a
    central ``/mcp``) each loop would duplicate the others' provider calls.
    """
    if settings.stdio_background_sync:
        service.start_background_sync()
    else:
        logger.info("stdio_background_sync_disabled")


async def _stdio_async() -> None:
    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    settings.log_timezone()
    settings.log_config_files()
    service, master_key = await build_service(settings)
    try:
        maybe_start_stdio_sync(service, settings)
        # Same create_app() the web mode uses — the ONLY difference between the
        # two modes is the mount_mcp transport arg below. HTTP middleware and
        # web routes are registered but nothing listens on them in stdio mode
        # (no uvicorn), so they cost only the boot-time registration.
        app = create_app(service=service, settings=settings, master_key=master_key)
        # Every tool call in this session runs as this actor (calls inherit the context).
        with await stdio_identity(app, service.cache, settings):
            await app.mount_mcp(transport="stdio", **mcp_mount_options(settings))
    finally:
        # As in web mode: the cache's non-daemon SQLite worker thread would keep the process alive.
        await service.stop_background_sync()
        await service.cache.close()


# --- web mode -------------------------------------------------------------


def build_server(app: Any, *, host: str, port: int, service: AggregatorService) -> uvicorn.Server:
    """Uvicorn server with bounded shutdown so a restart never waits on a stuck connection.

    On shutdown the app first ends SSE streams and wakes ``receive_messages`` waiters (those would
    otherwise hold the connection open until the long-poll expires), then uvicorn drains for at
    most ``SHUTDOWN_TIMEOUT_SECS``.

    Uvicorn takes the client address and ``https`` from forwarded headers only for the proxies
    ``TrustPolicy`` believes, so cookies, HSTS and rate limits see what the browser used.
    """
    forwarded_ips = TrustPolicy.from_env().uvicorn_forwarded_ips()
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_config=None,
        workers=1,
        timeout_graceful_shutdown=SHUTDOWN_TIMEOUT_SECS,
        timeout_keep_alive=_KEEP_ALIVE_SECS,
        limit_concurrency=_MAX_CONCURRENT_CONNECTIONS,
        proxy_headers=forwarded_ips is not None,
        forwarded_allow_ips=forwarded_ips or [],
    )

    def close_streams() -> None:
        service.close_streams()
        registry = getattr(getattr(app, "state", None), "wake_registry", None)
        if registry is not None:
            registry.wake_all()

    class _StreamClosingServer(uvicorn.Server):
        async def shutdown(self, sockets: Any = None) -> None:
            close_streams()
            await super().shutdown(sockets)

    return _StreamClosingServer(config)


T = TypeVar("T")


def _run(main: Coroutine[Any, Any, T], *, selector: bool = False) -> T:
    """Run ``main`` on a fresh loop; ``selector`` picks the Selector loop on Windows (psycopg3).

    A loop factory, not the event-loop policy API, which Python 3.14 deprecates.
    """
    if selector and sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(main)
    return asyncio.run(main)


def _run_web() -> None:
    """Start the full web application.

    On Windows flips the event loop to Selector so psycopg3 async works.
    The stdio reader is not used in this mode, so losing Proactor is fine.
    """
    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format, background=True)
    settings.log_timezone()
    settings.log_config_files()

    async def _serve() -> None:
        # Build adapter + service inside the running event loop so
        # aiosqlite/psycopg connections are tied to the loop that will
        # actually drive them. Veloce is ASGI-compatible; uvicorn drives it
        # the same way it drives FastAPI/Starlette.
        service, master_key = await build_service(settings)
        try:
            try:
                await check_bind_safety(settings.web_host, service.cache)
            except ConfigError as exc:
                raise SystemExit(f"error: {exc}") from exc
            service.start_background_sync()
            app = create_app(service=service, settings=settings, master_key=master_key)
            # Same create_app() as stdio; only the transport differs: HTTP here (so remote
            # MCP clients can hit /mcp over the network).
            app.mount_mcp(transport="http", path="/mcp", **http_mcp_options(settings))
            # SINGLE-PROCESS REQUIREMENT: the webhook replay cache, SSE subscriber registry and
            # agent WakeRegistry are process-local, so workers=1 is pinned here; anyone bypassing
            # this entrypoint (uvicorn CLI, PM2 cluster mode) must keep one process (README).
            await _print_welcome(app, service, settings, master_key)
            server = build_server(
                app, host=settings.web_host, port=settings.web_port, service=service
            )
            logger.info("single_process_mode", extra={"reason": "in-process state registries"})
            await server.serve()
        finally:
            # Any exit path (refused bind, port already in use, shutdown) must close the cache:
            # its non-daemon SQLite worker threads otherwise keep the process alive. uvicorn
            # re-raises the Ctrl+C it handled once serve() returns, and asyncio.Runner turns that
            # into a cancel of this task, so the close runs to completion even when cancelled.
            await _finish_even_if_cancelled(_shut_down(service))

    try:
        _run(_serve(), selector=True)
    except KeyboardInterrupt:
        # The Ctrl+C uvicorn already shut down for; the cache is closed by now.
        logger.info("stopped_by_ctrl_c")


async def _shut_down(service: AggregatorService) -> None:
    await service.stop_background_sync()
    await service.cache.close()


async def _finish_even_if_cancelled(step: Coroutine[Any, Any, None]) -> None:
    task = asyncio.ensure_future(step)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


# --- maintenance commands -----------------------------------------------------


async def _reindex(cache: Any) -> None:
    await cache.rebuild_fts()
    await cache.optimize_fts()


def _run_with_cache(action: Callable[[Any], Awaitable[None]]) -> None:
    """Open the configured database, run one maintenance action, close it."""
    from notesmcp.cache.unified import UnifiedCache

    async def _go() -> None:
        settings = Settings()
        cache = UnifiedCache(
            path=str(settings.sqlite_path), keep_migration_backups=settings.migration_backups_keep
        )
        await cache.open()
        try:
            await cache.migrate()
            await action(cache)
        finally:
            await cache.close()

    asyncio.run(_go())


async def _print_welcome(app: Any, service: Any, settings: Settings, master_key: Any) -> None:
    """Print where to open the app and, on a first run, the one-time setup address."""
    from notesmcp.startup import key_location, open_url, welcome_banner

    base = open_url(settings.web_host, settings.web_port)
    store = app.state.get("app_settings_store")
    first_run = store is not None and await store.password_hash() is None
    token = app.state.get("setup_token")
    print(
        welcome_banner(
            base_url=base,
            setup_url=f"{base}/setup?token={token}" if first_run and token else None,
            key_where=key_location(
                getattr(master_key, "source", "env"), getattr(master_key, "path", None)
            ),
        ),
        flush=True,
    )


async def _clear_password(cache: Any) -> None:
    from notesmcp.security.settings_store import AppSettingsStore

    await AppSettingsStore(cache=cache).set_password_hash(None)


# --- key minting ------------------------------------------------------------


def _run_mint_key(
    label: str, scope: str = "write", expires_days: int | None = None, kind: str = "agent"
) -> None:
    """Mint an API key before the server is reachable from other devices."""
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.security import api_keys

    async def _mint() -> str:
        settings = Settings()
        cache = UnifiedCache(
            path=str(settings.sqlite_path), keep_migration_backups=settings.migration_backups_keep
        )
        await cache.open()
        try:
            await cache.migrate()
            expires_at = (
                datetime.now(UTC) + timedelta(days=expires_days)
                if expires_days is not None
                else None
            )
            return (
                await api_keys.mint(
                    cache, label=label, scope=scope, expires_at=expires_at, kind=kind
                )
            ).token
        finally:
            await cache.close()

    print(asyncio.run(_mint()))


# --- doctor mode ----------------------------------------------------------


def _run_doctor() -> None:
    """Print resolved settings (redacted) + run migrations, then exit."""
    from notesmcp.doctor import run_doctor

    sys.exit(_run(run_doctor(), selector=True))


__all__ = ["main"]


if __name__ == "__main__":
    main()
