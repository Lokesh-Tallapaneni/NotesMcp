"""Line-based JSON-RPC for runtimes that speak it (Codex app-server, ACP agents).

A transport gives ``send`` and ``receive(timeout) -> str | None``; ``JsonRpc.pump`` reads until a
condition holds, answering the agent's own requests and enforcing the turn's idle and cap limits.
"""

from __future__ import annotations

import itertools
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from notesmcp.agent_sessions.runtime import TurnError

logger = logging.getLogger(__name__)

T = TypeVar("T")
Notification = Callable[[str, dict[str, Any]], None]
# Answers a request the agent sends to us; returns its result.
RequestHandler = Callable[[str, dict[str, Any]], dict[str, Any]]


class Transport(Protocol):
    def send(self, text: str) -> None:
        """Send one message; raises ``TurnError('crashed')`` when the peer is gone."""

    def receive(self, timeout: float) -> str | None:
        """One message, ``None`` after ``timeout`` s; raises ``TurnError('crashed')``."""


@dataclass(frozen=True, slots=True)
class Limits:
    idle_s: float
    cap_s: float


class RpcError(Exception):
    """The agent answered a request with an error."""

    def __init__(self, error: dict[str, Any]) -> None:
        self.code = error.get("code")
        self.message = str(error.get("message") or error)
        super().__init__(self.message)


class JsonRpc:
    """Requests, notifications and replies to the agent's requests over one transport."""

    def __init__(
        self,
        transport: Transport,
        *,
        header: bool,
        on_notification: Notification,
        on_request: RequestHandler,
    ) -> None:
        self._transport = transport
        self._header = header  # ACP sends "jsonrpc": "2.0"; the Codex app-server omits it.
        self._ids = itertools.count(1)
        self._on_notification = on_notification
        self._on_request = on_request
        self._results: dict[int, dict[str, Any]] = {}
        # Seconds the running ``pump`` adds to its cap: time a request handler waited on a person.
        self._grace = 0.0

    def _send(self, message: dict[str, Any]) -> None:
        if self._header:
            message = {"jsonrpc": "2.0", **message}
        self._transport.send(json.dumps(message))

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._send({"method": method, **({"params": params} if params is not None else {})})

    def send_request(self, method: str, params: dict[str, Any]) -> int:
        request_id = next(self._ids)
        self._send({"id": request_id, "method": method, "params": params})
        return request_id

    def request(self, method: str, params: dict[str, Any], limits: Limits) -> dict[str, Any]:
        """Send a request and wait for its answer; raises ``RpcError`` on an error answer."""
        request_id = self.send_request(method, params)
        return self.pump(lambda: self.take_result(request_id), limits)

    def take_result(self, request_id: int) -> dict[str, Any] | None:
        response = self._results.pop(request_id, None)
        if response is None:
            return None
        if "error" in response:
            raise RpcError(response["error"] or {})
        result = response.get("result")
        return result if isinstance(result, dict) else {}

    def pump(self, done: Callable[[], T | None], limits: Limits) -> T:
        """Read messages until ``done()`` returns a value; any message resets the idle clock."""
        deadline = time.monotonic() + limits.cap_s
        self._grace = 0.0
        while True:
            value = done()
            if value is not None:
                return value
            left = deadline + self._grace - time.monotonic()
            if left <= 0:
                raise TurnError("cap", f"the turn ran longer than {limits.cap_s:.0f} s")
            line = self._transport.receive(min(limits.idle_s, left))
            if line is None:
                if time.monotonic() >= deadline + self._grace:
                    raise TurnError("cap", f"the turn ran longer than {limits.cap_s:.0f} s")
                raise TurnError("idle", f"no output for {limits.idle_s:.0f} s")
            self._dispatch(line)

    def extend(self, seconds: float) -> None:
        """Add ``seconds`` to the running pump's cap (a handler waited on a person)."""
        self._grace += seconds

    def drain(self) -> None:
        """Handle whatever already arrived, without waiting."""
        while (line := self._transport.receive(0)) is not None:
            self._dispatch(line)

    def _dispatch(self, line: str) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        method = message.get("method")
        raw = message.get("params")
        params: dict[str, Any] = raw if isinstance(raw, dict) else {}
        if isinstance(method, str) and "id" in message:
            self._answer(message["id"], method, params)
        elif isinstance(method, str):
            self._on_notification(method, params)
        elif isinstance(message.get("id"), int):
            self._results[message["id"]] = message

    def _answer(self, request_id: Any, method: str, params: dict[str, Any]) -> None:
        try:
            result = self._on_request(method, params)
        except LookupError:
            self._send({"id": request_id, "error": {"code": -32601, "message": "not supported"}})
            return
        self._send({"id": request_id, "result": result})


__all__ = ["JsonRpc", "Limits", "RpcError", "Transport"]
