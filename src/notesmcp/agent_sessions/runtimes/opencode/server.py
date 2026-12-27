"""One ``opencode serve`` child: its HTTP API and its event stream, on loopback.

``--stdio`` prints the address as JSON, ends the server when this process goes away, and takes
the password out of its environment, so a command the agent runs cannot answer its own
permission requests.
"""

from __future__ import annotations

import json
import logging
import queue
import secrets
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import httpx

from notesmcp.agent_sessions.process import ChildExitedError, ChildProcess
from notesmcp.agent_sessions.runtime import TurnError
from notesmcp.agent_sessions.runtimes.opencode.isolation import Home, removed_environment
from notesmcp.agent_sessions.runtimes.opencode.spec import SPEC

logger = logging.getLogger(__name__)

_START_S: Final = 60.0
_CALL_S: Final = 30.0
_LOST: Final = object()
_USER: Final = "opencode"


class ApiError(Exception):
    """OpenCode refused a request, in its own words."""

    def __init__(self, status: int, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__(f"{status}: {message}")


class OpenCodeServer:
    """The child process, a client for its API, and its events in the order they came."""

    def __init__(self, child: ChildProcess) -> None:
        self._child = child
        self._http: httpx.Client | None = None
        self._events: queue.Queue[object] = queue.Queue()
        self._password = ""

    def launch(
        self,
        program: Sequence[str],
        *,
        workdir: Path,
        home: Home,
        providers: Mapping[str, object],
        mode: str,
    ) -> None:
        """Start the process; ``connect`` waits for it to answer."""
        self._password = secrets.token_urlsafe(32)
        argv = [*program, "serve", "--stdio", "--hostname", "127.0.0.1", "--port", "0"]
        try:
            self._child.start(
                argv,
                cwd=workdir,
                extra_env=home.environment(self._password, providers, mode),
                without_env=removed_environment(),
            )
        except OSError as e:
            raise TurnError("crashed", f"could not start {argv[0]}: {e}") from e

    def connect(self, *, workdir: Path, turn_left: float | None = None) -> None:
        """``turn_left``: what the turn that is waiting for this start has left, if one is."""
        wait_s = _START_S if turn_left is None else min(_START_S, turn_left)
        # trust_env off: a proxy setting must not carry loopback calls elsewhere.
        self._http = httpx.Client(
            base_url=self._address(wait_s),
            auth=(_USER, self._password),
            params={"location[directory]": str(workdir)},
            timeout=_CALL_S,
            trust_env=False,
        )
        self._subscribe(self._http)

    def _address(self, wait_s: float) -> str:
        deadline = time.monotonic() + wait_s
        while (left := deadline - time.monotonic()) > 0:
            try:
                line = self._child.read_line(timeout=left)
            except ChildExitedError as e:
                raise TurnError("crashed", exit_text(e)) from e
            try:
                said = json.loads(line or "")
            except ValueError:
                continue
            if isinstance(said, dict) and isinstance(said.get("url"), str):
                return str(said["url"])
        raise TurnError("crashed", f"{SPEC.label} did not start within {wait_s:.0f} s")

    def _subscribe(self, http: httpx.Client) -> None:
        """Read events into the queue from now on; returns once OpenCode is sending them."""
        ready = threading.Event()
        subscribed = threading.Event()

        def read() -> None:
            try:
                timeout = httpx.Timeout(_CALL_S, read=None)
                with http.stream("GET", "/api/event", timeout=timeout) as stream:
                    stream.raise_for_status()
                    for line in stream.iter_lines():
                        event = _event(line)
                        if event is not None:
                            self._events.put(event)
                            subscribed.set()
                            ready.set()
            except (httpx.HTTPError, RuntimeError) as e:  # RuntimeError: the client was closed
                logger.debug("opencode_events_ended", extra={"error": type(e).__name__})
            finally:
                self._events.put(_LOST)
                ready.set()

        threading.Thread(target=read, daemon=True, name="opencode-events").start()
        if not ready.wait(_CALL_S):
            raise TurnError("crashed", f"{SPEC.label} sent no events")
        if not subscribed.is_set():
            raise self._gone()

    def next_event(self, *, timeout: float) -> dict[str, Any] | None:
        """The next event, None after ``timeout`` seconds without one."""
        try:
            event = self._events.get(timeout=max(timeout, 0))
        except queue.Empty:
            return None
        if event is _LOST:
            self._events.put(_LOST)
            raise self._gone()
        assert isinstance(event, dict)
        return event

    def _gone(self) -> TurnError:
        """OpenCode exited, or cut the stream: events are lost, so the session starts again."""
        if self._child.wait_exit(5):
            try:
                while self._child.read_line(timeout=1) is not None:
                    pass
            except ChildExitedError as e:
                return TurnError("crashed", exit_text(e))
        self._child.kill_tree()
        return TurnError("crashed", f"{SPEC.label} stopped sending events")

    def call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = _CALL_S,
    ) -> Any:
        """The answer's ``data`` (or the whole answer when it has none); None when it is empty."""
        if self._http is None:
            raise TurnError("crashed", f"{SPEC.label} is not running")
        try:
            r = self._http.request(method, path, json=body, timeout=min(timeout, _CALL_S))
        except httpx.TimeoutException as e:
            raise TurnError("idle", f"{SPEC.label} did not answer a request") from e
        except (httpx.HTTPError, RuntimeError) as e:
            raise self._gone() from e
        try:
            answer = r.json() if r.content else None
        except ValueError as e:
            raise ApiError(r.status_code, "an answer that is not JSON") from e
        if r.is_error:
            said = answer.get("message") if isinstance(answer, dict) else None
            raise ApiError(r.status_code, str(said or f"error {r.status_code}"))
        return answer.get("data", answer) if isinstance(answer, dict) else answer

    def stop(self) -> None:
        # The tree at once: a graceful exit could leave a command it started behind.
        self._child.kill_tree()
        if self._http is not None:
            self._http.close()
            self._http = None


def _event(line: str) -> dict[str, Any] | None:
    if not line.startswith("data:"):
        return None
    try:
        event = json.loads(line[5:])
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def exit_text(e: ChildExitedError) -> str:
    tail = e.stderr_tail.strip().splitlines()
    return tail[-1] if tail else f"{SPEC.label} exited (code {e.returncode})"


__all__ = ["ApiError", "OpenCodeServer"]
