"""The web server on a background thread: the desktop window owns the main thread."""

from __future__ import annotations

import asyncio
import sys
import threading
from collections.abc import Callable
from typing import Any, Final

from notesmcp.config import Settings
from notesmcp.entrypoint import serve_web

_START_TIMEOUT_SECS: Final[float] = 90.0


class ServerThread:
    """Runs ``serve_web`` with its own event loop; ``start`` returns once it accepts calls."""

    def __init__(
        self, settings: Settings, *, configure_app: Callable[[Any], None] | None = None
    ) -> None:
        self._settings = settings
        self._configure_app = configure_app
        self._ready = threading.Event()
        self._failure: BaseException | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self._thread = threading.Thread(target=self._run, name="notesmcp-server", daemon=False)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._settings.web_port}"

    def start(self) -> int:
        """Start serving; returns the port, or raises why the server could not start."""
        self._thread.start()
        if not self._ready.wait(_START_TIMEOUT_SECS):
            self.stop()
            raise TimeoutError(f"NotesMCP did not start within {_START_TIMEOUT_SECS:.0f} seconds")
        if self._failure is not None:
            self._thread.join()
            raise self._failure
        return self._settings.web_port

    def stop(self, timeout: float = 15.0) -> None:
        """Shut the server down and wait for it (the database is closed on the way out)."""
        if not self._thread.is_alive():  # stopped already (uninstall stops it before quitting)
            return
        if self._loop is not None and self._stop is not None:
            self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(timeout)

    def _run(self) -> None:
        factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
        with asyncio.Runner(loop_factory=factory) as runner:
            try:
                runner.run(self._serve())
            except BaseException as exc:
                self._failure = exc
            finally:
                self._ready.set()

    async def _serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        await serve_web(
            self._settings,
            on_ready=lambda _port: self._ready.set(),
            stop=self._stop,
            configure_app=self._configure_app,
        )


__all__ = ["ServerThread"]
