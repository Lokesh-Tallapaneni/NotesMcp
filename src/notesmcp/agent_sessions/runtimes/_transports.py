"""Transports for ``_jsonrpc.JsonRpc``: a child's stdio, or a WebSocket the child serves."""

from __future__ import annotations

import time
from typing import Any

from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus
from websockets.sync.client import ClientConnection, connect

from notesmcp.agent_sessions.process import ChildExitedError, ChildProcess
from notesmcp.agent_sessions.runtime import TurnError


def exit_text(e: ChildExitedError, label: str) -> str:
    tail = e.stderr_tail.strip().splitlines()
    return tail[-1] if tail else f"{label} exited (code {e.returncode})"


class StdioTransport:
    def __init__(self, child: ChildProcess, label: str) -> None:
        self._child = child
        self._label = label

    def send(self, text: str) -> None:
        try:
            self._child.write_line(text)
        except ChildExitedError as e:
            raise TurnError("crashed", exit_text(e, self._label)) from e

    def receive(self, timeout: float) -> str | None:
        try:
            return self._child.read_line(timeout=timeout)
        except ChildExitedError as e:
            raise TurnError("crashed", exit_text(e, self._label)) from e


class WebSocketTransport:
    def __init__(self, connection: ClientConnection, child: ChildProcess, label: str) -> None:
        self._ws = connection
        self._child = child
        self._label = label

    @classmethod
    def open(
        cls, url: str, token: str, child: ChildProcess, label: str, *, wait_s: float = 30
    ) -> WebSocketTransport:
        """Connect once the child listens; fails fast if the child exits first."""
        deadline = time.monotonic() + wait_s
        last: Exception | None = None
        while time.monotonic() < deadline:
            if not child.alive:
                raise TurnError("crashed", child.stderr_tail().strip() or f"{label} exited")
            try:
                ws = connect(url, additional_headers={"Authorization": f"Bearer {token}"})
            except InvalidStatus as e:
                raise TurnError("crashed", f"{label} refused the connection: {e}") from e
            except (OSError, InvalidHandshake) as e:
                last = e
                time.sleep(0.2)
                continue
            return cls(ws, child, label)
        raise TurnError("crashed", f"{label} did not start listening: {last}")

    def _gone(self, e: Exception) -> TurnError:
        tail = self._child.stderr_tail().strip().splitlines()
        return TurnError("crashed", tail[-1] if tail else f"{self._label} closed: {e}")

    def send(self, text: str) -> None:
        try:
            self._ws.send(text)
        except ConnectionClosed as e:
            raise self._gone(e) from e

    def receive(self, timeout: float) -> str | None:
        try:
            data: Any = self._ws.recv(timeout=timeout)
        except TimeoutError:
            return None
        except ConnectionClosed as e:
            raise self._gone(e) from e
        return data if isinstance(data, str) else bytes(data).decode("utf-8", errors="replace")

    def close(self) -> None:
        self._ws.close()


__all__ = ["StdioTransport", "WebSocketTransport", "exit_text"]
