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
import contextlib
import functools
import logging
import os
import signal
import sys
import threading
from collections.abc import Awaitable, Callable, Coroutine, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import httpx
import uvicorn

from notesmcp.aggregator import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError, NotesMCPError
from notesmcp.logging_setup import configure_logging
from notesmcp.mcp_surface import http_mcp_options, mcp_mount_options, stdio_identity
from notesmcp.registry import lookup
from notesmcp.security.public_listener import mark_remote
from notesmcp.security.startup import check_bind_safety
from notesmcp.storage.contract import Backend
from notesmcp.web import state as app_state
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
    commands = parser.add_subparsers(dest="command", metavar="{db,agent}")
    db = commands.add_parser("db", help="Database tools.")
    db_commands = db.add_subparsers(dest="db_command", required=True)
    copy = db_commands.add_parser(
        "copy",
        help="Copy every table to another database (SQLite or Postgres), then check the counts.",
        description=(
            "Copy every table to another database and check the row counts. Stop the server "
            "first. The target must be empty unless --force."
        ),
    )
    copy.add_argument(
        "--to",
        required=True,
        metavar="URL",
        help="The database to copy into: sqlite:///<file> "
        "or postgresql://<user>:<password>@<host>/<db>.",
    )
    copy.add_argument(
        "--from",
        dest="source",
        metavar="URL",
        default=None,
        help="The database to copy from (default: the configured one).",
    )
    copy.add_argument(
        "--force",
        action="store_true",
        help="Replace what the target holds, after a confirmation that names the row count.",
    )
    _add_agent_commands(commands)
    args = parser.parse_args(argv)
    try:
        # First, so a provider plugin that fails to load is reported like any config error.
        lookup.load()
        _dispatch(args)
    except NotesMCPError as exc:
        # A typed error is an ordinary mistake (a config, a path): one line, no traceback.
        raise SystemExit(f"error: {exc}") from exc


def _dispatch(args: argparse.Namespace) -> None:
    if args.command == "db":
        _run_db_copy(args)
    elif args.command == "agent":
        _run_agent_command(args)
    elif args.mint_key:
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
        print("sign-in password and sign-in codes cleared; the master key signs in again")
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
    """Start the stdio MCP subprocess (on Windows on the Proactor loop its stdin reader needs)."""
    asyncio.run(_stdio_async())


def check_stdio_database(settings: Settings, *, platform: str = sys.platform) -> None:
    """Refuse Postgres for a stdio server on Windows, before anything is opened.

    psycopg's async driver needs the Selector loop and the stdio reader the Proactor loop.
    """
    if platform == "win32" and settings.database().backend is Backend.POSTGRES:
        raise ConfigError(
            "a stdio MCP server cannot use a Postgres database on Windows: run "
            "`notesmcp --web` on that database and point your MCP client at "
            "`notesmcp --mcp-bridge` (it relays stdio to the running server), or run under WSL"
        )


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
    check_stdio_database(settings)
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


def build_server(
    app: Any, *, host: str, port: int, service: AggregatorService, public: bool = False
) -> uvicorn.Server:
    """Uvicorn server with bounded shutdown so a restart never waits on a stuck connection.

    On shutdown the app first ends SSE streams and wakes ``receive_messages`` waiters (those would
    otherwise hold the connection open until the long-poll expires), then uvicorn drains for at
    most ``SHUTDOWN_TIMEOUT_SECS``.

    Uvicorn takes the client address and ``https`` from forwarded headers only for the proxies
    ``TrustPolicy`` believes, so cookies, HSTS and rate limits see what the browser used.

    ``public`` is the internet-mode listener: ``mark_remote`` already decided the caller, the
    main server runs the app's startup and owns the signals.
    """
    forwarded_ips = None if public else app.state.trust_policy.uvicorn_forwarded_ips()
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
        lifespan="off" if public else "auto",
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

    class _PublicServer(_StreamClosingServer):
        @contextlib.contextmanager
        def capture_signals(self) -> Iterator[None]:
            yield

    return (_PublicServer if public else _StreamClosingServer)(config)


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
    try:
        _run(serve_web(settings, welcome=True), selector=True)
    except ConfigError as exc:
        raise SystemExit(f"error: {exc}") from exc
    except KeyboardInterrupt:
        # The Ctrl+C uvicorn already shut down for; the cache is closed by now.
        logger.info("stopped_by_ctrl_c")


async def serve_web(
    settings: Settings,
    *,
    welcome: bool = False,
    on_ready: Callable[[int], None] | None = None,
    stop: asyncio.Event | None = None,
    configure_app: Callable[[Any], None] | None = None,
) -> None:
    """Serve the web app until shut down; the CLI's ``--web`` and the desktop app share it.

    ``configure_app`` sees the app before it serves (the desktop app adds its controls);
    ``on_ready`` gets the port once the server accepts connections; setting ``stop`` shuts it
    down as a signal would. A refused start raises its typed error.
    """
    # Build adapter + service inside the running event loop so aiosqlite/psycopg connections are
    # tied to the loop that will actually drive them.
    service, master_key = await build_service(settings, serving=True)
    https: Any = None
    supervisor: Any = None
    try:
        await check_bind_safety(
            settings.web_host,
            service.cache,
            allow_unauthenticated=settings.allow_unauthenticated_api,
        )
        service.start_background_sync()
        app = create_app(service=service, settings=settings, master_key=master_key)
        if configure_app is not None:
            configure_app(app)
        # Same create_app() as stdio; only the transport differs: HTTP here (so remote
        # MCP clients can hit /mcp over the network).
        app.mount_mcp(
            transport="http",
            path="/mcp",
            **http_mcp_options(settings, app_state.mcp_sessions(app)),
        )
        supervisor = await _start_agent_supervisor(app, service, settings)
        # SINGLE-PROCESS REQUIREMENT: the webhook replay cache, SSE subscriber registry and
        # agent WakeRegistry are process-local, so workers=1 is pinned here; anyone bypassing
        # this entrypoint (uvicorn CLI, PM2 cluster mode) must keep one process (README).
        if welcome:
            await _print_welcome(app, service, settings, master_key)
        server = build_server(app, host=settings.web_host, port=settings.web_port, service=service)
        logger.info("single_process_mode", extra={"reason": "in-process state registries"})
        public = None
        if settings.access_mode == "internet":
            from notesmcp.desktop.ports import is_free

            if not is_free("127.0.0.1", settings.public_port):
                # A tunnel the user set up points at this port: moving it would break that.
                raise ConfigError(
                    f"port {settings.public_port} for internet access is in use by another "
                    "program; free it or set public_port in config.toml"
                )
            # Caddy or the user's tunnel connects here, never to the main port.
            public = build_server(
                mark_remote(app, scheme="https"),
                host="127.0.0.1",
                port=settings.public_port,
                service=service,
                public=True,
            )
            logger.info("public_listener", extra={"port": settings.public_port})
            if settings.internet_via == "domain" and settings.public_url:
                https = await _start_https(app, settings)
        abandoned = asyncio.Event()

        async def watch_handoff() -> None:
            await service.cache.wait_until_abandoned()
            abandoned.set()

        watching = asyncio.create_task(watch_handoff(), name="handoff-abandoned")
        try:
            await _serve_until(
                server,
                settings.web_port,
                on_ready=on_ready,
                stop=stop,
                also=public,
                abandoned=abandoned,
            )
        finally:
            watching.cancel()
        if abandoned.is_set():
            # Exiting with an error lets the host start this server again with the current state.
            raise ConfigError(
                "this server handed the database to a replacement that went away without it; "
                "it does not take it back, so it stops to be started again"
            )
    finally:
        # Any exit path (refused bind, port already in use, shutdown) must close the cache, even
        # when a step before it fails: its non-daemon SQLite worker threads otherwise keep the
        # process alive. uvicorn re-raises the Ctrl+C it handled once serve() returns, and
        # asyncio.Runner turns that into a cancel of this task, so the close runs to completion
        # even when cancelled.
        try:
            if supervisor is not None:
                await _finish_even_if_cancelled(supervisor.stop())
        finally:
            try:
                if https is not None:
                    https.stop()
            finally:
                await _finish_even_if_cancelled(_shut_down(service))


async def _start_agent_supervisor(app: Any, service: Any, settings: Settings) -> Any:
    """Run the managed agents (web mode only); they reach this server's /mcp on loopback."""
    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.services.automation_agent_runs import run_loop
    from notesmcp.storage.agent_ids import database_mark
    from notesmcp.web.state import wake_registry

    wake = wake_registry(app)
    if wake is None:
        raise ConfigError("the agent wake registry is missing; create_app must install it")
    supervisor = Supervisor(
        service,
        wake=wake,
        mcp_url=f"http://127.0.0.1:{settings.web_port}/mcp",
        state_root=settings.agent_state_root,
        database=database_mark(settings.database()),
    )
    app.state.agent_supervisor = supervisor
    await supervisor.start()
    supervisor.also_run(functools.partial(run_loop, service, wake, supervisor))
    return supervisor


async def _start_https(app: Any, settings: Settings) -> Any:
    """Caddy in front of the public listener; a failure is shown in Settings, not fatal."""
    from urllib.parse import urlsplit

    from notesmcp.desktop.caddy import CaddyProcess, caddy_dir, ensure_caddy
    from notesmcp.desktop.release_info import load_release_info

    folder = caddy_dir(settings.sqlite_path.parent)
    try:
        binary = await asyncio.to_thread(ensure_caddy, folder, info=load_release_info())
        caddy = CaddyProcess(
            binary,
            domain=urlsplit(settings.public_url or "").hostname or "",
            upstream_port=settings.public_port,
            data_dir=folder,
            internal_ca=settings.caddy_internal_ca,
        )
        caddy.start()
    except (NotesMCPError, OSError, httpx.HTTPError) as exc:
        # The window and local tools keep working; Settings > Access says what to fix.
        logger.error("https_not_started", extra={"reason": str(exc)})
        app.state.https_problem = f"HTTPS could not start: {exc}"
        return None
    app.state.caddy = caddy
    return caddy


async def _serve_until(
    server: uvicorn.Server,
    port: int,
    *,
    on_ready: Callable[[int], None] | None,
    stop: asyncio.Event | None,
    also: uvicorn.Server | None = None,
    abandoned: asyncio.Event | None = None,
) -> None:
    with _sigterm_ends_serve():
        await _serve_and_watch(
            server, port, on_ready=on_ready, stop=stop, also=also, abandoned=abandoned
        )


@contextlib.contextmanager
def _sigterm_ends_serve() -> Iterator[None]:
    """Let SIGTERM (systemd, Docker) end ``serve()`` like Ctrl+C, so cleanup code runs.

    Uvicorn drains on SIGTERM, then re-raises it under the handler it found; the default one
    would kill the process before the cache is closed and the instance lock released.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(signal.SIGTERM, lambda signum, frame: None)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


async def _serve_and_watch(
    server: uvicorn.Server,
    port: int,
    *,
    on_ready: Callable[[int], None] | None,
    stop: asyncio.Event | None,
    also: uvicorn.Server | None = None,
    abandoned: asyncio.Event | None = None,
) -> None:
    serving = asyncio.create_task(server.serve())
    watchers: list[asyncio.Task[Any]] = []
    # The public listener lives and stops with the main server (which takes the signals).
    public_serving = asyncio.create_task(also.serve()) if also is not None else None
    if on_ready is not None:

        async def announce() -> None:
            while not server.started:
                await asyncio.sleep(0.02)
            on_ready(port)

        watchers.append(asyncio.create_task(announce()))
    for ending in (stop, abandoned):
        if ending is None:
            continue

        async def stop_when_set(event: asyncio.Event = ending) -> None:
            await event.wait()
            server.should_exit = True

        watchers.append(asyncio.create_task(stop_when_set()))
    try:
        await serving
    finally:
        for watcher in watchers:
            watcher.cancel()
        if also is not None and public_serving is not None:
            also.should_exit = True
            await public_serving


async def _shut_down(service: AggregatorService) -> None:
    try:
        await service.stop_background_sync()
    finally:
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
    from notesmcp.bootstrap import cache_for

    async def _go() -> None:
        settings = Settings()
        cache = cache_for(settings)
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
    from notesmcp.security.two_step import turn_off_two_step

    await AppSettingsStore(cache=cache).set_password_hash(None)
    await turn_off_two_step(cache)


# --- key minting ------------------------------------------------------------


def _run_mint_key(
    label: str, scope: str = "write", expires_days: int | None = None, kind: str = "agent"
) -> None:
    """Mint an API key before the server is reachable from other devices."""
    from notesmcp.bootstrap import cache_for
    from notesmcp.security import api_keys

    async def _mint() -> str:
        settings = Settings()
        cache = cache_for(settings)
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


# --- agent listen / channel -------------------------------------------------


def _add_agent_commands(commands: Any) -> None:
    agent = commands.add_parser("agent", help="Hear a key's agent inbox in a session you run.")
    agent_commands = agent.add_subparsers(dest="agent_command", required=True)
    listen = agent_commands.add_parser(
        "listen",
        help="Print one JSON line per message that arrives (run it under Claude Code's Monitor).",
    )
    channel = agent_commands.add_parser(
        "channel",
        help="A stdio MCP server that pushes messages into a Claude Code session (a channel).",
    )
    for sub in (listen, channel):
        sub.add_argument(
            "--server",
            metavar="URL",
            default=None,
            help="The NotesMCP web server (default: http://127.0.0.1:<web_port>).",
        )
        sub.add_argument(
            "--key",
            metavar="KEY",
            default=None,
            help="The agent's API key (default: NOTESMCP_API_KEY; none on this computer means "
            "the local inbox).",
        )
    listen.add_argument("--name", default=None, help="Register the key under this name first.")


def _run_agent_command(args: argparse.Namespace) -> None:
    """Run ``agent listen`` or ``agent channel`` until stopped; exit 2 when the key is refused."""
    from notesmcp.agent_sessions.channel import serve_channel
    from notesmcp.agent_sessions.listen import listen, print_line, print_note

    server = args.server or f"http://127.0.0.1:{Settings().web_port}"
    key = args.key or os.environ.get("NOTESMCP_API_KEY") or None
    if args.agent_command == "listen":
        work = listen(server, key, name=args.name, out=print_line, say=print_note)
    else:
        work = serve_channel(server, key, say=print_note)
    try:
        code = _run(work)
    except KeyboardInterrupt:
        code = 0
    if code:
        sys.exit(code)


# --- db copy --------------------------------------------------------------


def _run_db_copy(args: argparse.Namespace) -> None:
    """Copy all data to the ``--to`` database; exits non-zero when a count differs."""
    from notesmcp.db_copy import run_db_copy

    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    code = _run(
        run_db_copy(
            target=args.to,
            source=args.source,
            force=args.force,
            settings=settings,
            ask=input,
            out=print,
        ),
        selector=True,
    )
    if code:
        sys.exit(code)


# --- doctor mode ----------------------------------------------------------


def _run_doctor() -> None:
    """Print resolved settings (redacted) + run migrations, then exit."""
    from notesmcp.doctor import run_doctor

    sys.exit(_run(run_doctor(), selector=True))


__all__ = ["main", "serve_web"]


if __name__ == "__main__":
    main()
