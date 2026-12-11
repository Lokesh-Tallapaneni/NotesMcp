"""Claude Code kept in one process: ``claude -p --input-format stream-json``.

Each turn is one user message written to stdin; the turn ends at the ``result`` event. The
session id comes with the events and resumes the conversation after a restart (``--resume``).
"""

from __future__ import annotations

import json
import os
import shutil
import time
from typing import Any, Final

from notesmcp.agent_sessions.process import ChildExitedError, ChildProcess
from notesmcp.agent_sessions.runtime import MCP_SERVER_NAME, RuntimeConfig, TurnError, TurnResult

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
_GRACE_S: Final = 3.0


class ClaudeRuntime:
    """One Claude Code session; see ``runtime.Runtime``."""

    label: Final = "Claude Code"
    program_name: Final = "claude"

    def __init__(self, config: RuntimeConfig) -> None:
        self._config = config
        self._child = ChildProcess()
        self._session_ref = config.session_ref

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
        if self._config.program is not None:
            return self._config.program
        found = shutil.which(self.program_name)
        if found is None:
            raise TurnError("crashed", "Claude Code (claude) is not installed on this computer")
        return (found,)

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
                "--output-format", "stream-json", "--verbose",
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

    def run_turn(self, text: str, *, idle_s: float, cap_s: float) -> TurnResult:
        message = {"type": "user", "message": {"role": "user", "content": text}}
        try:
            self._child.write_line(json.dumps(message))
        except ChildExitedError as e:
            raise TurnError("crashed", _exit_text(e)) from e
        deadline = time.monotonic() + cap_s
        sent_to: set[str] = set()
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
            if event.get("type") == "assistant":
                sent_to.update(_send_targets(event))
            elif event.get("type") == "result":
                if event.get("is_error"):
                    raise TurnError("refused", str(event.get("result") or event.get("subtype")))
                return TurnResult(
                    text=str(event.get("result") or ""),
                    session_ref=self._session_ref,
                    sent_to=frozenset(sent_to),
                )

    def stop(self) -> None:
        self._child.close_stdin()
        self._child.wait_exit(_GRACE_S)
        self._child.kill_tree()


def _event(line: str) -> dict[str, Any] | None:
    """A JSON object line, or None for anything else the program printed."""
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _send_targets(event: dict[str, Any]) -> set[str]:
    content = (event.get("message") or {}).get("content") or []
    return {
        str(block["input"]["to"])
        for block in content
        if isinstance(block, dict)
        and block.get("type") == "tool_use"
        and block.get("name") == _SEND_TOOL
        and isinstance(block.get("input"), dict)
        and block["input"].get("to")
    }


def _exit_text(e: ChildExitedError) -> str:
    tail = e.stderr_tail.strip().splitlines()
    return tail[-1] if tail else f"Claude Code exited (code {e.returncode})"


__all__ = ["ClaudeRuntime"]
