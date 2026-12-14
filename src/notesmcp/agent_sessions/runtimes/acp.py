"""Agents that speak the Agent Client Protocol over stdio, kept in one session (Hermes first).

Each turn is ``session/prompt``; the reply is the ``agent_message_chunk`` text streamed before the
request returns its ``stopReason``. The agent's permission requests are answered from the
agent's mode, since nobody is there to answer them. Another ACP agent is one more ``AcpAgent``.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from notesmcp.agent_sessions.process import ChildProcess
from notesmcp.agent_sessions.runtime import (
    MCP_SERVER_NAME,
    Progress,
    ProgressSink,
    RuntimeConfig,
    StepOutcome,
    TurnError,
    TurnResult,
    step_label,
)
from notesmcp.agent_sessions.runtimes._jsonrpc import JsonRpc, Limits, RpcError
from notesmcp.agent_sessions.runtimes._transports import StdioTransport

logger = logging.getLogger(__name__)

_SETUP: Final = Limits(idle_s=60, cap_s=180)
_READ_KINDS: Final = frozenset({"read", "search", "think"})
_EDIT_KINDS: Final = _READ_KINDS | {"edit", "delete", "move"}
_OK_STOPS: Final = frozenset({"end_turn", "max_tokens", "max_turn_requests"})
_ACP_OUTCOMES: Final[dict[str, StepOutcome]] = {"completed": "done", "failed": "failed"}
# ACP tool kinds as the Claude Code tool names ``step_label`` knows.
_ACP_TOOLS: Final = {"read": "Read", "edit": "Edit", "delete": "Edit", "move": "Edit",
                     "execute": "Bash", "search": "Grep"}  # fmt: skip


@dataclass(frozen=True, slots=True)
class AcpAgent:
    label: str
    # Ways to start the agent in ACP mode, tried in order: (program, extra args).
    commands: tuple[tuple[str, tuple[str, ...]], ...]
    # Folders searched when the program is not on PATH.
    extra_dirs: tuple[Path, ...] = ()


def _hermes_dirs() -> tuple[Path, ...]:
    home = Path.home()
    local = os.environ.get("LOCALAPPDATA")
    dirs = [home / ".local" / "bin", home / ".hermes" / "bin"]
    if local:
        dirs.insert(0, Path(local) / "hermes" / "bin")
    return tuple(dirs)


HERMES: Final = AcpAgent(
    label="Hermes Agent",
    commands=(("hermes-acp", ()), ("hermes", ("acp",))),
    extra_dirs=_hermes_dirs(),
)


def find_program(agent: AcpAgent) -> tuple[str, ...] | None:
    """The argv that starts ``agent`` in ACP mode, or None when it is not installed."""
    for program, args in agent.commands:
        found = shutil.which(program)
        if found is None:
            for folder in agent.extra_dirs:
                path = folder / (f"{program}.exe" if sys.platform == "win32" else program)
                if path.is_file():
                    found = str(path)
                    break
        if found is not None:
            return (found, *args)
    return None


def _inside(path: str, folder: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(folder.resolve())
    except (OSError, ValueError):
        return False


def _is_notesmcp_tool(tool_call: dict[str, Any]) -> bool:
    title = str(tool_call.get("title") or "").lower()
    return MCP_SERVER_NAME in title


def _acp_label(update: dict[str, Any], title: str, raw: dict[str, Any]) -> str:
    """A step label from an ACP tool call's kind, location and input, never its output."""
    if _is_notesmcp_tool(update):
        name = title.lower().split(MCP_SERVER_NAME, 1)[1].strip("_-:. ")
        return f"NotesMCP: {name}" if name else "NotesMCP"
    tool = _ACP_TOOLS.get(str(update.get("kind") or ""))
    if tool is None:
        return title or "Tool"
    args = dict(raw)
    locations = update.get("locations") or []
    if locations and isinstance(locations[0], dict) and locations[0].get("path"):
        args.setdefault("path", locations[0]["path"])
    return step_label(tool, args)


class AcpRuntime:
    """One ACP session; see ``runtime.Runtime``."""

    def __init__(self, config: RuntimeConfig, agent: AcpAgent = HERMES) -> None:
        self._config = config
        self._agent = agent
        self._child = ChildProcess()
        self._session_ref = config.session_ref
        self._rpc: JsonRpc | None = None
        self._can_load = False
        self._turn_text: list[str] = []
        self._sent_to: set[str] = set()
        self._in_turn = False
        self._progress: ProgressSink | None = None
        self._step_labels: dict[str, str] = {}

    @property
    def label(self) -> str:
        return self._agent.label

    @property
    def session_ref(self) -> str | None:
        return self._session_ref

    @property
    def alive(self) -> bool:
        return self._child.alive

    def _program(self) -> tuple[str, ...]:
        if self._config.program is not None:
            return self._config.program
        found = find_program(self._agent)
        if found is None:
            raise TurnError("crashed", f"{self._agent.label} is not installed on this computer")
        return found

    def _mcp_servers(self) -> list[dict[str, Any]]:
        cfg = self._config
        return [{
            "type": "http",
            "name": MCP_SERVER_NAME,
            "url": cfg.mcp_url,
            "headers": [{"name": "Authorization", "value": f"Bearer {cfg.mcp_token}"}],
        }]  # fmt: skip

    def start(self) -> None:
        argv = self._program()
        try:
            self._child.start(argv, cwd=self._config.workdir, env=os.environ)
        except OSError as e:
            raise TurnError("crashed", f"could not start {argv[0]}: {e}") from e
        self._rpc = JsonRpc(
            StdioTransport(self._child, self._agent.label),
            header=True,
            on_notification=self._on_notification,
            on_request=self._on_request,
        )
        init = self._rpc.request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {
                    "fs": {"readTextFile": False, "writeTextFile": False},
                    "terminal": False,
                },
                "clientInfo": {"name": "notesmcp", "version": "1"},
            },
            _SETUP,
        )
        self._can_load = bool((init.get("agentCapabilities") or {}).get("loadSession"))
        self._open_session()

    def _open_session(self) -> None:
        assert self._rpc is not None
        base = {"cwd": str(self._config.workdir), "mcpServers": self._mcp_servers()}
        if self._session_ref and self._can_load:
            try:
                self._rpc.request("session/load", {**base, "sessionId": self._session_ref}, _SETUP)
            except RpcError as e:
                logger.warning(
                    "acp_load_failed", extra={"session_id": self._session_ref, "error": e.message}
                )
            else:
                return
        result = self._rpc.request("session/new", base, _SETUP)
        self._session_ref = str(result["sessionId"])

    def _on_notification(self, method: str, params: dict[str, Any]) -> None:
        if method != "session/update" or not self._in_turn:
            return
        update = params.get("update") or {}
        kind = update.get("sessionUpdate")
        if kind in ("agent_message_chunk", "agent_thought_chunk"):
            content = update.get("content") or {}
            piece = str(content.get("text") or "") if content.get("type") == "text" else ""
            if kind == "agent_message_chunk":
                self._turn_text.append(piece)
            if piece:
                self._report(Progress("text" if kind == "agent_message_chunk" else "thinking",
                                      text=piece))  # fmt: skip
        elif kind in ("tool_call", "tool_call_update"):
            title = str(update.get("title") or "")
            given = update.get("rawInput")
            raw: dict[str, Any] = given if isinstance(given, dict) else {}
            if MCP_SERVER_NAME in title and "send_message" in title and raw.get("to_prefix"):
                self._sent_to.add(str(raw["to_prefix"]))
            self._step(update, title, raw)

    def _report(self, progress: Progress) -> None:
        if self._progress is not None:
            self._progress(progress)

    def _step(self, update: dict[str, Any], title: str, raw: dict[str, Any]) -> None:
        step_id = str(update.get("toolCallId") or "")
        if not step_id:
            return
        if step_id not in self._step_labels:
            self._step_labels[step_id] = _acp_label(update, title, raw)
            self._report(Progress("step", step_id=step_id, label=self._step_labels[step_id]))
        outcome = _ACP_OUTCOMES.get(str(update.get("status") or ""))
        if outcome is not None:
            label = self._step_labels[step_id]
            self._report(Progress("step", step_id=step_id, label=label, outcome=outcome))

    def _on_request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method != "session/request_permission":
            raise LookupError(method)
        tool_call = params.get("toolCall") or {}
        options = params.get("options") or []
        wanted = "allow" if self._allows(tool_call) else "reject"
        for option in options:
            if str(option.get("kind", "")).startswith(wanted):
                return {"outcome": {"outcome": "selected", "optionId": option["optionId"]}}
        return {"outcome": {"outcome": "cancelled"}}

    def _allows(self, tool_call: dict[str, Any]) -> bool:
        mode = self._config.permission_mode
        if mode == "full" or _is_notesmcp_tool(tool_call):
            return True
        kind = str(tool_call.get("kind") or "other")
        paths = [
            str(loc.get("path")) for loc in tool_call.get("locations") or [] if loc.get("path")
        ]
        inside = all(_inside(p, self._config.workdir) for p in paths)
        if mode == "edit":
            return kind in _EDIT_KINDS and inside
        return kind in _READ_KINDS and inside

    def run_turn(
        self, text: str, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None = None
    ) -> TurnResult:
        rpc = self._rpc
        if rpc is None or not self.alive:
            raise TurnError("crashed", f"{self._agent.label} is not running")
        self._turn_text, self._sent_to, self._in_turn = [], set(), True
        self._progress, self._step_labels = on_progress, {}
        prompt = {"sessionId": self._session_ref, "prompt": [{"type": "text", "text": text}]}
        try:
            result = rpc.request("session/prompt", prompt, Limits(idle_s=idle_s, cap_s=cap_s))
        except RpcError as e:
            raise TurnError("refused", e.message) from e
        except TurnError as e:
            if e.kind in ("idle", "cap") and self.alive:
                rpc.notify("session/cancel", {"sessionId": self._session_ref})
            raise
        finally:
            self._in_turn, self._progress = False, None
        stop = str(result.get("stopReason") or "end_turn")
        if stop not in _OK_STOPS:
            raise TurnError("refused", f"{self._agent.label} stopped: {stop}")
        return TurnResult(
            text="".join(self._turn_text).strip(),
            session_ref=self._session_ref,
            sent_to=frozenset(self._sent_to),
        )

    def stop(self) -> None:
        self._child.close_stdin()
        self._child.wait_exit(3.0)
        self._child.kill_tree()


def hermes_runtime(config: RuntimeConfig) -> AcpRuntime:
    return AcpRuntime(config, HERMES)


__all__ = ["HERMES", "AcpAgent", "AcpRuntime", "find_program", "hermes_runtime"]
