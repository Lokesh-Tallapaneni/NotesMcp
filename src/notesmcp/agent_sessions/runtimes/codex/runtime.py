"""Codex kept in one app-server thread, over a loopback WebSocket with a capability token.

The WebSocket (not stdio) lets a person attach a Codex terminal to the same thread with
``codex --remote``; the runtime starts a turn only when the thread is idle, so its turns queue
behind theirs. Each turn is ``turn/start``; it ends at ``turn/completed`` and the reply is the
last ``agentMessage`` item.
"""

from __future__ import annotations

import logging
import secrets
import socket
from datetime import UTC, datetime
from typing import Any, Final

from notesmcp.agent_sessions.process import PROCESS_RECORD, ChildProcess
from notesmcp.agent_sessions.runtime import (
    MCP_SERVER_NAME,
    Progress,
    ProgressSink,
    RuntimeConfig,
    StepOutcome,
    TurnError,
    TurnResult,
    limited_error,
    step_label,
)
from notesmcp.agent_sessions.runtimes._jsonrpc import JsonRpc, Limits, RpcError
from notesmcp.agent_sessions.runtimes._transports import WebSocketTransport
from notesmcp.agent_sessions.runtimes.codex.spec import SPEC
from notesmcp.core.secure_file import private_dir, write_private

logger = logging.getLogger(__name__)

_SANDBOX: Final[dict[str, str]] = {
    "read-only": "read-only",
    "edit": "workspace-write",
    "full": "danger-full-access",
}
TOKEN_ENV: Final = "NOTESMCP_AGENT_TOKEN"
ATTACH_TOKEN_ENV: Final = "NOTESMCP_CODEX_TOKEN"
_MCP: Final = f"mcp_servers.{MCP_SERVER_NAME}"
_CLIENT: Final = {"clientInfo": {"name": "notesmcp", "version": "1"}}
_SETUP: Final = Limits(idle_s=60, cap_s=120)
_THINKING: Final = frozenset({"item/reasoning/textDelta", "item/reasoning/summaryTextDelta"})
_STEP_ITEMS: Final = frozenset({"commandExecution", "fileChange", "mcpToolCall", "webSearch"})
_ITEM_OUTCOMES: Final[dict[str, StepOutcome]] = {
    "completed": "done", "failed": "failed", "declined": "failed",
}  # fmt: skip


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class CodexRuntime:
    """One Codex thread; see ``runtime.Runtime``."""

    def __init__(self, config: RuntimeConfig) -> None:
        self._config = config
        self._child = ChildProcess(record=config.state_dir / PROCESS_RECORD)
        self._session_ref = config.session_ref
        self._transport: WebSocketTransport | None = None
        self._rpc: JsonRpc | None = None
        self._port: int | None = None
        self._token = ""
        self._busy = False
        self._turn_done: dict[str, Any] | None = None
        self._last_text = ""
        self._sent_to: set[str] = set()
        self._progress: ProgressSink | None = None
        # The account's rate-limit windows ("primary", "secondary"), merged from sparse updates.
        self._windows: dict[str, dict[str, Any]] = {}

    @property
    def session_ref(self) -> str | None:
        return self._session_ref

    @property
    def alive(self) -> bool:
        return self._child.alive

    @property
    def pid(self) -> int | None:
        return self._child.pid

    @property
    def attach_command(self) -> str | None:
        """How a person opens this thread in a Codex terminal (loopback only)."""
        if self._port is None:
            return None
        return (
            f"{ATTACH_TOKEN_ENV}={self._token} codex --remote ws://127.0.0.1:{self._port} "
            f"--remote-auth-token-env {ATTACH_TOKEN_ENV}"
        )

    def _program(self) -> tuple[str, ...]:
        return SPEC.require_program(self._config.program)

    def start(self) -> None:
        cfg = self._config
        self._token = secrets.token_urlsafe(32)
        token_file = (private_dir(cfg.state_dir) / "codex-ws-token").resolve()
        write_private(token_file, self._token)
        self._port = _free_port()
        argv = [*self._program(), "app-server",
                "--listen", f"ws://127.0.0.1:{self._port}",
                "--ws-auth", "capability-token", "--ws-token-file", str(token_file),
                "-c", f'{_MCP}.url="{cfg.mcp_url}"',
                "-c", f'{_MCP}.bearer_token_env_var="{TOKEN_ENV}"']  # fmt: skip
        try:
            self._child.start(argv, cwd=cfg.workdir, extra_env={TOKEN_ENV: cfg.mcp_token})
        except OSError as e:
            raise TurnError("crashed", f"could not start {argv[0]}: {e}") from e
        url = f"ws://127.0.0.1:{self._port}"
        self._transport = WebSocketTransport.open(url, self._token, self._child, SPEC.label)
        self._rpc = JsonRpc(
            self._transport,
            header=False,
            on_notification=self._on_notification,
            on_request=self._on_request,
        )
        try:
            self._rpc.request("initialize", _CLIENT, _SETUP)
            self._rpc.notify("initialized")
            self._open_thread()
        except RpcError as e:
            # Codex's own sentence (not signed in, say), as a refused turn gives it.
            raise TurnError("refused", f"{SPEC.label}: {e.message}") from e
        except (KeyError, TypeError) as e:
            raise TurnError("crashed", f"{SPEC.label} answered setup without {e}") from e

    def _thread_params(self) -> dict[str, Any]:
        cfg = self._config
        params: dict[str, Any] = {
            "cwd": str(cfg.workdir),
            "sandbox": _SANDBOX[cfg.permission_mode],
            "approvalPolicy": "never",
        }
        if cfg.model:
            params["model"] = cfg.model
        return params

    def _open_thread(self) -> None:
        assert self._rpc is not None
        if self._session_ref:
            try:
                result = self._rpc.request(
                    "thread/resume",
                    {**self._thread_params(), "threadId": self._session_ref},
                    _SETUP,
                )
            except RpcError as e:
                logger.warning(
                    "codex_resume_failed",
                    extra={"thread_id": self._session_ref, "error": e.message},
                )
            else:
                self._session_ref = str(result["thread"]["id"])
                return
        result = self._rpc.request("thread/start", self._thread_params(), _SETUP)
        self._session_ref = str(result["thread"]["id"])

    def _on_notification(self, method: str, params: dict[str, Any]) -> None:
        if params.get("threadId") not in (None, self._session_ref):
            return
        if method == "account/rateLimits/updated":
            snapshot = params.get("rateLimits") or {}
            for name in ("primary", "secondary"):
                if isinstance(snapshot.get(name), dict):
                    self._windows[name] = {**self._windows.get(name, {}), **snapshot[name]}
        elif method == "thread/status/changed":
            self._busy = (params.get("status") or {}).get("type") == "active"
        elif method == "turn/completed":
            self._turn_done = params.get("turn") or {}
        elif method == "item/agentMessage/delta" and params.get("delta"):
            self._report(Progress("text", text=str(params["delta"])))
        elif method in _THINKING and params.get("delta"):
            self._report(Progress("thinking", text=str(params["delta"])))
        elif method == "item/started":
            self._report_step(params.get("item") or {}, "running")
        elif method == "item/completed":
            item = params.get("item") or {}
            self._report_step(item, _ITEM_OUTCOMES.get(str(item.get("status") or ""), "done"))
            if item.get("type") == "agentMessage":
                self._last_text = str(item.get("text") or "")
            elif (
                item.get("type") == "mcpToolCall"
                and item.get("server") == MCP_SERVER_NAME
                and item.get("tool") == "send_message"
            ):
                to = (item.get("arguments") or {}).get("to_prefix")
                if to:
                    self._sent_to.add(str(to))

    def _report(self, progress: Progress) -> None:
        if self._progress is not None:
            self._progress(progress)

    def _report_step(self, item: dict[str, Any], outcome: StepOutcome) -> None:
        if item.get("type") in _STEP_ITEMS and item.get("id"):
            label = _item_label(item)
            self._report(Progress("step", step_id=str(item["id"]), label=label, outcome=outcome))

    def _on_request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        # approvalPolicy "never" means Codex should not ask; anything it asks is declined.
        raise LookupError(method)

    def run_turn(
        self, text: str, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None = None
    ) -> TurnResult:
        rpc = self._rpc
        if rpc is None or not self.alive:
            raise TurnError("crashed", f"{SPEC.label} is not running")
        limits = Limits(idle_s=idle_s, cap_s=cap_s)
        rpc.drain()
        if self._busy:
            # A person's turn from an attached terminal is running: wait for it, not over it.
            rpc.pump(lambda: True if not self._busy else None, Limits(idle_s=cap_s, cap_s=cap_s))
        self._turn_done, self._last_text, self._sent_to = None, "", set()
        self._progress = on_progress
        try:
            rpc.request(
                "turn/start",
                {"threadId": self._session_ref, "input": [{"type": "text", "text": text}]},
                limits,
            )
            done = rpc.pump(lambda: self._turn_done, limits)
        except RpcError as e:
            raise TurnError("refused", e.message) from e
        finally:
            self._progress = None
        if done.get("status") == "failed":
            raise self._failed(done.get("error") or {})
        return TurnResult(
            text=self._last_text, session_ref=self._session_ref, sent_to=frozenset(self._sent_to)
        )

    def _failed(self, error: dict[str, Any]) -> TurnError:
        message = str(error.get("message") or "the turn failed")
        if error.get("codexErrorInfo") == "usageLimitExceeded":
            return TurnError("limited", message, resume_at=self._limit_resets())
        return limited_error(message) or TurnError("refused", message)

    def _limit_resets(self) -> datetime | None:
        """When every full window has reset: the latest reset among them, if Codex said."""
        resets = [
            w["resetsAt"] for w in self._windows.values()
            if w.get("usedPercent", 0) >= 100 and isinstance(w.get("resetsAt"), int)
        ]  # fmt: skip
        return datetime.fromtimestamp(max(resets), UTC) if resets else None

    def stop(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        # The app-server writes the thread as it goes; it has no clean way out over a socket.
        self._child.kill_tree()
        self._port = None


def _item_label(item: dict[str, Any]) -> str:
    """A step label for a Codex item, from its command, paths or tool, never its output."""
    kind = item.get("type")
    if kind == "commandExecution":
        return step_label("Bash", {"command": item.get("command")})
    if kind == "fileChange":
        changes = item.get("changes") or []
        first = changes[0] if changes and isinstance(changes[0], dict) else {}
        return step_label("Edit", {"path": first.get("path")})
    if kind == "mcpToolCall":
        server, tool = str(item.get("server") or ""), str(item.get("tool") or "")
        if server == MCP_SERVER_NAME:
            return step_label(f"mcp__{MCP_SERVER_NAME}__{tool}", {})
        return f"{server}: {tool}" if server else tool
    return step_label("Grep", {"query": item.get("query")})


__all__ = ["ATTACH_TOKEN_ENV", "CodexRuntime"]
