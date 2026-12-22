"""Entry point of the packaged app (``NotesMCP.exe`` / the AppImage).

No flag opens the desktop app. Desktop-only flags are handled here; every other flag (``--web``,
``--doctor``, ``--mint-key`` ...) goes to the ``notesmcp`` command unchanged.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from notesmcp.config import Settings
from notesmcp.desktop.instance import LOG_FILES, InstanceLock, ask_running
from notesmcp.desktop.updates import install_pending_update, make_updater
from notesmcp.logging_setup import configure_logging

_LOG_KEEP_BYTES: Final[int] = 5 * 1024 * 1024


_BRIDGE_KEY_ENV: Final[str] = "NOTESMCP_BRIDGE_KEY"


def _start_velopack() -> None:
    """Velopack's install, update and uninstall hooks run first, and may exit the process."""
    if not getattr(sys, "frozen", False):  # only an installed build has Velopack's manifest
        return
    try:
        import velopack
    except ImportError:  # a source checkout without the desktop extra
        return
    # A pending update is installed by us, after checking it against the signed manifest.
    velopack.App().set_auto_apply_on_startup(False).run()


def _log_to_file_when_windowed(folder: Path) -> None:
    """A windowed build has no console: write what would go to stderr to a log file."""
    if sys.stderr is not None and sys.stdout is not None:
        return
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / LOG_FILES[0]
    if path.exists() and path.stat().st_size > _LOG_KEEP_BYTES:
        path.replace(folder / LOG_FILES[1])
    stream = path.open("a", encoding="utf-8", buffering=1)
    sys.stderr = sys.stdout = stream


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="NotesMCP",
        description=(
            "NotesMCP desktop app. With no flag it opens its window. Other flags (--web, "
            "--doctor, --mint-key, ...) work as for the notesmcp command."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--background", action="store_true", help="Start with only the tray icon (at sign-in)."
    )
    mode.add_argument(
        "--serve", action="store_true", help="Run the server without a window (a service)."
    )
    mode.add_argument("--quit", action="store_true", help="Stop the running desktop app.")
    mode.add_argument(
        "--setup", action="store_true", help="Answer the setup questions in this terminal."
    )
    mode.add_argument(
        "--install-service",
        action="store_true",
        help="Linux: run NotesMCP as a systemd service (as root: for the whole machine).",
    )
    mode.add_argument(
        "--uninstall-service", action="store_true", help="Linux: stop and remove the service."
    )
    mode.add_argument(
        "--mcp-bridge",
        action="store_true",
        help="Relay MCP on stdin/stdout to the running NotesMCP (for stdio-only AI tools).",
    )
    parser.add_argument(
        "--url", help="With --mcp-bridge: another computer's NotesMCP address (needs a key)."
    )
    parser.add_argument(
        "--key",
        help=f"With --mcp-bridge --url: its API key (or set {_BRIDGE_KEY_ENV}, kept out of ps).",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="With --mcp-bridge --url: allow a plain http:// address (the key is sent readable).",
    )
    parser.add_argument(
        "--delete-data",
        action="store_true",
        help="With --uninstall-service: also delete the notes and settings.",
    )
    return parser


def _bridge(args: argparse.Namespace) -> int:
    from notesmcp.desktop.bridge import run_bridge

    # MCP is UTF-8 JSON lines; a Windows console would otherwise use its code page.
    for stream in (sys.stdin, sys.stdout):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", newline="\n")
    key = args.key or os.environ.get(_BRIDGE_KEY_ENV) or None
    return asyncio.run(
        run_bridge(
            url=args.url, key=key, stdin=sys.stdin, stdout=sys.stdout, insecure=args.insecure
        )
    )


def _service_command(args: argparse.Namespace) -> int:
    """``--install-service`` / ``--uninstall-service``: print each step, or why it stopped."""
    if not sys.platform.startswith("linux"):
        print("--install-service and --uninstall-service are for Linux.", file=sys.stderr)
        return 2
    from notesmcp.core.errors import ConfigError
    from notesmcp.desktop.linux_service import install_service, uninstall_service

    root = os.geteuid() == 0
    try:
        if args.install_service:
            image = os.environ.get("APPIMAGE")
            done = install_service(root=root, appimage=Path(image) if image else None)
        else:
            done = uninstall_service(root=root, delete_data=args.delete_data)
    except (ConfigError, subprocess.CalledProcessError, OSError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    for line in done:
        print(line)
    return 0


def _serve_headless(settings: Settings) -> int:
    from notesmcp.entrypoint import serve_web

    folder = settings.sqlite_path.parent
    lock = InstanceLock.acquire(folder)
    if lock is None:
        print("NotesMCP is already running for this data folder.", file=sys.stderr)
        return 1
    try:
        configure_logging(level=settings.log_level, fmt=settings.log_format, background=True)
        settings.log_config_files()

        if install_pending_update(headless=True, apply_hour=settings.update_hour):
            return 0  # systemd starts the new version once this process has exited

        def ready(port: int) -> None:
            lock.write_runtime(port=port, token="")

        async def serve() -> None:
            stop = asyncio.Event()

            def add_updates(app: Any) -> None:
                app.state.service.updates = make_updater(
                    headless=True, on_exit=stop.set, apply_hour=settings.update_hour
                )

            await serve_web(
                settings, welcome=True, on_ready=ready, stop=stop, configure_app=add_updates
            )

        asyncio.run(serve())
    finally:
        lock.release()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    _start_velopack()
    args, rest = _parser().parse_known_args(argv)
    if rest:
        from notesmcp.entrypoint import main as cli_main

        cli_main(rest)
        return 0
    if args.delete_data and not args.uninstall_service:
        _parser().error("--delete-data goes with --uninstall-service")
    if (args.url or args.key) and not args.mcp_bridge:
        _parser().error("--url and --key go with --mcp-bridge")
    if args.mcp_bridge:
        return _bridge(args)
    if args.install_service or args.uninstall_service:
        return _service_command(args)
    if args.setup:
        from notesmcp.desktop.terminal_setup import run_terminal_setup

        run_terminal_setup()
        return 0
    settings = Settings()
    if args.quit:
        return 0 if ask_running(settings.sqlite_path.parent, "quit", wait_secs=2) else 1
    if args.serve:
        return _serve_headless(settings)
    _log_to_file_when_windowed(settings.sqlite_path.parent / "logs")
    configure_logging(level=settings.log_level, fmt=settings.log_format, background=True)
    from notesmcp.desktop.shell import run_desktop

    return run_desktop(background=args.background)


if __name__ == "__main__":
    raise SystemExit(main())
