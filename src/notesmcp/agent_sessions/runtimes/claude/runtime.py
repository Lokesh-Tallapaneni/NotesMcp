"""Claude Code kept in one process: ``claude -p --input-format stream-json``.

Each turn is one user message written to stdin; the turn ends at the ``result`` event. The
session id comes with the events and resumes the conversation after a restart (``--resume``).
``--include-partial-messages`` adds ``stream_event`` lines: the answer and thinking in pieces.
An ``interrupt`` control request ends the running turn with an error result and keeps the
process and session (checked against Claude Code 2.1.348).
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from notesmcp.agent_sessions.process import ChildExitedError, ChildProcess
from notesmcp.agent_sessions.runtime import (
    MCP_SERVER_NAME,
    Progress,
    ProgressKind,
    ProgressSink,
    RuntimeConfig,
    StepOutcome,
    TurnError,
    TurnResult,
    limited_error,
    step_label,
)
from notesmcp.agent_sessions.runtimes.claude.spec import SPEC

logger = logging.getLogger(__name__)

_READ_TOOLS: Final = "Read,Grep,Glob"
_MODE_FLAGS: Final[dict[str, tuple[str, ...]]] = {
    # dontAsk refuses any tool not listed instead of prompting: nobody can answer a prompt here.
    "read-only": ("--permission-mode", "dontAsk", "--allowedTools",
                  f"{_READ_TOOLS},mcp__{MCP_SERVER_NAME}"),
    "edit": ("--permission-mode", "dontAsk", "--allowedTools",
             f"{_READ_TOOLS},Edit,Write,NotebookEdit,mcp__{MCP_SERVER_NAME}"),
    "full": ("--permission-mode", "bypassPermissions"),
}  # fmt: skip
_SEND_TOOL: Final = f"mcp__{MCP_SERVER_NAME}__send_message"
_DELTAS: Final[dict[str, tuple[ProgressKind, str]]] = {
    "text_delta": ("text", "text"),
    "thinking_delta": ("thinking", "thinking"),
}
_GRACE_S: Final = 3.0
_STOPPED: Final = "stopped by you"


class ClaudeRuntime:
    """One Claude Code session; see ``runtime.Runtime``."""

    def __init__(self, config: RuntimeConfig) -> None:
        self._config = config
        self._child = ChildProcess()
        self._session_ref = config.session_ref
        self._in_turn = False
        self._stopping = False
        self._requests = 0

    @property
    def session_ref(self) -> str | None:
        return self._session_ref

    @property
    def alive(self) -> bool:
        return self._child.alive

    @property
    def pid(self) -> int | None:
        return self._child.pid

    def _program(self) -> tuple[str, ...]:
        return SPEC.require_program(self._config.program)

    def _mcp_config_file(self) -> str:
        cfg = self._config
        cfg.state_dir.mkdir(parents=True, exist_ok=True)
        path = cfg.state_dir / "claude-mcp.json"
        server = {
            "type": "http",
            "url": cfg.mcp_url,
            "headers": {"Authorization": f"Bearer {cfg.mcp_token}"},
        }
        path.write_text(json.dumps({"mcpServers": {MCP_SERVER_NAME: server}}), encoding="utf-8")
        return str(path)

    def _argv(self) -> list[str]:
        cfg = self._config
        argv = [*self._program(), "-p", "--input-format", "stream-json",
                "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                "--mcp-config", self._mcp_config_file(), "--strict-mcp-config",
                *_MODE_FLAGS[cfg.permission_mode]]  # fmt: skip
        if cfg.model:
            argv += ["--model", cfg.model]
        if self._session_ref:
            argv += ["--resume", self._session_ref]
        return argv

    def start(self) -> None:
        argv = self._argv()
        try:
            self._child.start(argv, cwd=self._config.workdir, env=os.environ)
        except OSError as e:
            raise TurnError("crashed", f"could not start {argv[0]}: {e}") from e

    def run_turn(
        self, text: str, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None = None
    ) -> TurnResult:
        message = {"type": "user", "message": {"role": "user", "content": text}}
        self._stopping, self._in_turn = False, True
        try:
            try:
                self._child.write_line(json.dumps(message))
            except ChildExitedError as e:
                raise TurnError("crashed", _exit_text(e)) from e
            return self._read_turn(idle_s=idle_s, cap_s=cap_s, on_progress=on_progress)
        finally:
            self._in_turn = False

    def _read_turn(
        self, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None
    ) -> TurnResult:
        deadline = time.monotonic() + cap_s
        sent_to: set[str] = set()
        steps = _Steps(on_progress)
        limit: _Limit | None = None
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TurnError("cap", f"the turn ran longer than {cap_s:.0f} s")
            try:
                line = self._child.read_line(timeout=min(idle_s, left))
            except ChildExitedError as e:
                raise TurnError("crashed", _exit_text(e)) from e
            if line is None:
                if time.monotonic() >= deadline:
                    raise TurnError("cap", f"the turn ran longer than {cap_s:.0f} s")
                raise TurnError("idle", f"no output for {idle_s:.0f} s")
            event = _event(line)
            if event is None:
                continue
            if isinstance(event.get("session_id"), str):
                self._session_ref = event["session_id"]
            kind = event.get("type")
            if kind == "rate_limit_event":
                limit = _Limit.read(event.get("rate_limit_info"))
            elif kind == "stream_event":
                steps.delta(event.get("event") or {})
            elif kind == "assistant":
                sent_to.update(_send_targets(event))
                steps.started(_blocks(event, "tool_use"))
            elif kind == "user":
                steps.ended(_blocks(event, "tool_result"))
            elif kind == "result":
                if event.get("is_error") and self._stopping:
                    raise TurnError("stopped", _STOPPED)
                if event.get("is_error"):
                    raise _turn_error(str(event.get("result") or event.get("subtype")), limit)
                return TurnResult(
                    text=str(event.get("result") or ""),
                    session_ref=self._session_ref,
                    sent_to=frozenset(sent_to),
                )

    def interrupt(self) -> None:
        if not self._in_turn:
            return
        self._stopping = True
        self._requests += 1
        request = {
            "type": "control_request",
            "request_id": f"notesmcp-{self._requests}",
            "request": {"subtype": "interrupt"},
        }
        try:
            self._child.write_line(json.dumps(request))
        except ChildExitedError:
            logger.debug("claude_interrupt_after_exit")

    def stop(self) -> None:
        self._child.close_stdin()
        self._child.wait_exit(_GRACE_S)
        self._child.kill_tree()


@dataclass(frozen=True, slots=True)
class _Limit:
    """The account's rate-limit state from this turn's last ``rate_limit_event``."""

    rejected: bool
    resets_at: datetime | None

    @classmethod
    def read(cls, info: object) -> _Limit | None:
        if not isinstance(info, dict):
            return None
        resets = info.get("resetsAt")
        at = datetime.fromtimestamp(resets, UTC) if isinstance(resets, int | float) else None
        return cls(rejected=info.get("status") == "rejected", resets_at=at)


def _turn_error(message: str, limit: _Limit | None) -> TurnError:
    """An error result: ``limited`` while the account's limit refuses requests, else refused."""
    if limit is not None and limit.rejected:
        return TurnError("limited", message, resume_at=limit.resets_at)
    return limited_error(message) or TurnError("refused", message)


def _event(line: str) -> dict[str, Any] | None:
    """A JSON object line, or None for anything else the program printed."""
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


class _Steps:
    """Turns one turn's stream events into ``Progress`` for the sink, if there is one."""

    def __init__(self, sink: ProgressSink | None) -> None:
        self._sink = sink
        self._labels: dict[str, str] = {}

    def delta(self, stream_event: dict[str, Any]) -> None:
        if self._sink is None or stream_event.get("type") != "content_block_delta":
            return
        delta = stream_event.get("delta") or {}
        found = _DELTAS.get(str(delta.get("type")))
        if found is not None and delta.get(found[1]):
            kind, field = found
            self._sink(Progress(kind, text=str(delta[field])))

    def started(self, tool_uses: list[dict[str, Any]]) -> None:
        for block in tool_uses:
            step_id = str(block.get("id") or "")
            if self._sink is None or not step_id or step_id in self._labels:
                continue
            given = block.get("input")
            label = step_label(
                str(block.get("name") or ""), given if isinstance(given, dict) else {}
            )
            self._labels[step_id] = label
            self._sink(Progress("step", step_id=step_id, label=label))

    def ended(self, tool_results: list[dict[str, Any]]) -> None:
        for block in tool_results:
            step_id = str(block.get("tool_use_id") or "")
            if self._sink is None or step_id not in self._labels:
                continue
            outcome: StepOutcome = "failed" if block.get("is_error") else "done"
            self._sink(
                Progress("step", step_id=step_id, label=self._labels[step_id], outcome=outcome)
            )


def _blocks(event: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    content = (event.get("message") or {}).get("content") or []
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict) and b.get("type") == kind]


def _send_targets(event: dict[str, Any]) -> set[str]:
    return {
        str(block["input"]["to_prefix"])
        for block in _blocks(event, "tool_use")
        if block.get("name") == _SEND_TOOL
        and isinstance(block.get("input"), dict)
        and block["input"].get("to_prefix")
    }


def _exit_text(e: ChildExitedError) -> str:
    tail = e.stderr_tail.strip().splitlines()
    return tail[-1] if tail else f"{SPEC.label} exited (code {e.returncode})"


__all__ = ["ClaudeRuntime"]
