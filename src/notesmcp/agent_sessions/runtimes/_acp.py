"""Agents that speak the Agent Client Protocol over stdio, kept in one session.

Each turn is ``session/prompt``; the reply is the ``agent_message_chunk`` text streamed before the
request returns its ``stopReason``. The agent's permission requests are answered from the
agent's mode (``_permissions``), which can change between two requests. An ACP agent is a
runtime folder whose runtime subclasses ``AcpRuntime`` with its own ``RuntimeSpec`` (``hermes/``).
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any, Final

from notesmcp.agent_sessions.process import PROCESS_RECORD, ChildProcess
from notesmcp.agent_sessions.runtime import (
    MCP_SERVER_NAME,
    ModelChoice,
    Progress,
    ProgressSink,
    RuntimeConfig,
    RuntimeSpec,
    StepOutcome,
    ToolAsk,
    ToolAsker,
    TurnError,
    TurnResult,
    ask_label,
    step_label,
)
from notesmcp.agent_sessions.runtimes._jsonrpc import JsonRpc, Limits, RpcError
from notesmcp.agent_sessions.runtimes._permissions import ToolCall, decide
from notesmcp.agent_sessions.runtimes._permissions import answer as answer_tool
from notesmcp.agent_sessions.runtimes._transports import StdioTransport

logger = logging.getLogger(__name__)

_SETUP: Final = Limits(idle_s=60, cap_s=180)
_DETAIL_CHARS: Final = 2000
_PATH_KEYS: Final = ("path", "file_path", "filepath")
_NOTESMCP_TOOL: Final = re.compile(rf"mcp_{MCP_SERVER_NAME}_[a-z][a-z0-9_]*")
_READ_KINDS: Final = frozenset({"read", "search", "think"})
_EDIT_KINDS: Final = frozenset({"edit", "delete", "move"})
_OK_STOPS: Final = frozenset({"end_turn", "max_tokens", "max_turn_requests"})
_ACP_OUTCOMES: Final[dict[str, StepOutcome]] = {"completed": "done", "failed": "failed"}
# Hermes titles its helper call "delegate_task: 2 tasks: <first goal>".
_DELEGATE_TITLE: Final = re.compile(
    r"delegate_task\b:?\s*(?:(?P<count>\d+) tasks?:)?\s*(?P<about>.*)", re.S
)
# ACP tool kinds as the Claude Code tool names ``step_label`` knows.
_ACP_TOOLS: Final = {"read": "Read", "edit": "Edit", "delete": "Edit", "move": "Edit",
                     "execute": "Bash", "search": "Grep"}  # fmt: skip


def _tool_call(tool_call: dict[str, Any]) -> ToolCall:
    """An ACP tool call as the permission policy sees it."""
    kind = str(tool_call.get("kind") or "other")
    # Thinking touches no file; any other read or edit must name what it touches.
    paths = _paths(tool_call) or ((".",) if kind == "think" else ())
    return ToolCall(
        kind="read" if kind in _READ_KINDS else "edit" if kind in _EDIT_KINDS else "other",
        paths=paths,
        notesmcp=kind == "other" and not paths and _is_notesmcp_tool(tool_call.get("title")),
    )


def _is_notesmcp_tool(title: object) -> bool:
    """The title is exactly one of this server's MCP tools as ACP names it
    (``mcp_notesmcp_find_items``); display text such as a filename never is."""
    return isinstance(title, str) and _NOTESMCP_TOOL.fullmatch(title) is not None


def _paths(tool_call: dict[str, Any]) -> tuple[str, ...]:
    """Every path a tool call names: its locations, its diffs and its input. Hermes sends an
    edit's path only in the diff and the input, and a path the check misses is no path at all."""
    found: list[str] = []
    for part in [*(tool_call.get("locations") or []), *(tool_call.get("content") or [])]:
        if isinstance(part, dict) and isinstance(part.get("path"), str):
            found.append(part["path"])
    raw = tool_call.get("rawInput")
    if isinstance(raw, dict):
        nested = raw.get("arguments")
        for args in (raw, nested if isinstance(nested, dict) else {}):
            found += [str(args[k]) for k in _PATH_KEYS if isinstance(args.get(k), str)]
    return tuple(dict.fromkeys(found))


def _ask(tool_call: dict[str, Any], call: ToolCall, workdir: Path) -> ToolAsk:
    """A permission request as put to the person: its step label and the command or paths."""
    given = tool_call.get("rawInput")
    raw: dict[str, Any] = given if isinstance(given, dict) else {}
    label = ask_label(_acp_label(tool_call, str(tool_call.get("title") or ""), raw))
    nested = raw.get("arguments")
    args: dict[str, Any] = nested if isinstance(nested, dict) else raw
    command = next((str(args[k]) for k in ("command", "code") if isinstance(args.get(k), str)), "")
    # One line per file: Hermes names an edit both absolutely and from the folder.
    files = dict.fromkeys(str((workdir / p).resolve()) for p in call.paths)
    return ToolAsk(label=label, detail=command[:_DETAIL_CHARS] or "\n".join(files))


def _models(result: dict[str, Any]) -> tuple[tuple[ModelChoice, ...], str | None]:
    """The models a ``session/new`` or ``session/load`` answer offers, and the one in use."""
    found = result.get("models")
    if not isinstance(found, dict):
        return (), None
    choices = tuple(
        ModelChoice(id=str(m["modelId"]), name=str(m.get("name") or m["modelId"]),
                    description=str(m.get("description") or ""))
        for m in found.get("availableModels") or []
        if isinstance(m, dict) and m.get("modelId")
    )  # fmt: skip
    current = found.get("currentModelId")
    return choices, str(current) if current else None


def _helper_label(title: str) -> str | None:
    """``Started a helper: <task>`` for Hermes' ``delegate_task`` title, else None.

    Over ACP Hermes runs helpers in the background: the call ends once they are sent off, and their
    results come back at the start of the agent's next turn, so the step says it started them.
    """
    match = _DELEGATE_TITLE.match(title)
    if match is None:
        return None
    count, about = int(match["count"] or 1), " ".join(match["about"].split())
    started = "Started a helper" if count == 1 else f"Started {count} helpers"
    return f"{started}: {about}" if about else started


def _acp_label(update: dict[str, Any], title: str, raw: dict[str, Any]) -> str:
    """A step label from an ACP tool call's kind, location and input, never its output."""
    helper = _helper_label(title)
    if helper is not None:
        return helper
    if MCP_SERVER_NAME in title.lower():
        name = title.lower().split(MCP_SERVER_NAME, 1)[1].strip("_-:. ")
        return f"NotesMCP: {name}" if name else "NotesMCP"
    tool = _ACP_TOOLS.get(str(update.get("kind") or ""))
    if tool is None:
        return title or "Tool"
    args = dict(raw)
    paths = _paths(update)
    if paths:
        args.setdefault("path", paths[0])
    return step_label(tool, args)


def _chunk_text(update: dict[str, Any], kind: str) -> str:
    """The text an ``agent_message_chunk`` carries, else empty."""
    content = update.get("content") or {}
    if kind != "agent_message_chunk" or content.get("type") != "text":
        return ""
    return str(content.get("text") or "")


class AcpRuntime:
    """One ACP session; see ``runtime.Runtime``."""

    def __init__(self, config: RuntimeConfig, spec: RuntimeSpec) -> None:
        self._config = config
        self._spec = spec
        self._child = ChildProcess(record=config.state_dir / PROCESS_RECORD)
        self._session_ref = config.session_ref
        self._rpc: JsonRpc | None = None
        self._can_load = False
        self._turn_text: list[str] = []
        self._earlier: list[str] = []
        self._last_update = ""
        self._turn_ended = False
        self._sent_to: set[str] = set()
        self._in_turn = False
        self._stopping = False
        self._progress: ProgressSink | None = None
        self._step_labels: dict[str, str] = {}
        self._mode = config.permission_mode
        self._models: tuple[ModelChoice, ...] = ()
        # The provider's own model, used when the agent's model is cleared.
        self._default_model: str | None = None
        # The model to change to before the next prompt; the RPC is read on the turn's thread.
        self._model_wanted: str | None = config.model
        self._model_in_use: str | None = None
        self._asker: ToolAsker | None = None

    @property
    def label(self) -> str:
        return self._spec.label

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
        return self._spec.require_program(self._config.program)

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
            self._child.start(argv, cwd=self._config.workdir)
        except OSError as e:
            raise TurnError("crashed", f"could not start {argv[0]}: {e}") from e
        self._rpc = JsonRpc(
            StdioTransport(self._child, self._spec.label),
            header=True,
            on_notification=self._on_notification,
            on_request=self._on_request,
        )
        try:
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
        except RpcError as e:
            # The agent's own sentence ("authentication required"), as a refused turn gives it.
            raise TurnError("refused", f"{self._spec.label}: {e.message}") from e
        except (KeyError, TypeError) as e:
            raise TurnError("crashed", f"{self._spec.label} answered setup without {e}") from e

    def _open_session(self) -> None:
        assert self._rpc is not None
        base = {"cwd": str(self._config.workdir), "mcpServers": self._mcp_servers()}
        if self._session_ref and self._can_load:
            try:
                loaded = self._rpc.request(
                    "session/load", {**base, "sessionId": self._session_ref}, _SETUP
                )
            except RpcError as e:
                logger.warning(
                    "acp_load_failed", extra={"session_id": self._session_ref, "error": e.message}
                )
            else:
                self._read_models(loaded)
                return
        result = self._rpc.request("session/new", base, _SETUP)
        self._session_ref = str(result["sessionId"])
        self._read_models(result)

    def _read_models(self, result: dict[str, Any]) -> None:
        self._models, self._model_in_use = _models(result)
        self._default_model = self._model_in_use

    def models(self) -> tuple[ModelChoice, ...]:
        return self._models

    def switch(self, *, permission_mode: str, model: str | None) -> None:
        self._mode = permission_mode
        self._model_wanted = model

    def set_asker(self, asker: ToolAsker | None) -> None:
        self._asker = asker

    def _use_wanted_model(self, rpc: JsonRpc, limits: Limits) -> None:
        """Change the session's model if the agent's differs; the provider checks the id."""
        wanted = self._model_wanted or self._default_model
        if not self._models or wanted is None or wanted == self._model_in_use:
            return
        try:
            rpc.request("session/set_model", {"sessionId": self._session_ref, "modelId": wanted},
                        limits)  # fmt: skip
        except RpcError as e:
            raise TurnError(
                "refused", f"{self._spec.label} cannot use {wanted}: {e.message}"
            ) from e
        self._model_in_use = wanted

    def _on_notification(self, method: str, params: dict[str, Any]) -> None:
        if method != "session/update" or not self._in_turn:
            return
        update = params.get("update") or {}
        kind = str(update.get("sessionUpdate") or "")
        self._mark_turn_end(kind, update)
        self._last_update = kind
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

    def _mark_turn_end(self, kind: str, update: dict[str, Any]) -> None:
        """Keep the answer of a turn Hermes ran on its own apart from the answer to this prompt.

        ``hermes acp`` relays every turn of its session, and a background helper's result is a turn
        of its own, run as the next prompt arrives. A turn ends with its usage, then its settings
        (``usage_update`` then ``config_option_update``); text or a tool call after that belongs to
        the next turn, so the text so far was an earlier answer.
        """
        if kind == "config_option_update" and self._last_update == "usage_update":
            self._turn_ended = bool("".join(self._turn_text).strip())
        elif self._turn_ended and (kind == "tool_call" or _chunk_text(update, kind)):
            self._earlier.append("".join(self._turn_text).strip())
            # A message that turn sent does not stand for this prompt's answer.
            self._turn_text, self._sent_to, self._turn_ended = [], set(), False

    def _report(self, progress: Progress) -> None:
        if self._progress is not None:
            self._progress(progress)

    def _step(self, update: dict[str, Any], title: str, raw: dict[str, Any]) -> None:
        step_id = str(update.get("toolCallId") or "")
        if not step_id:
            return
        if step_id not in self._step_labels:
            self._step_labels[step_id] = _acp_label(update, title, raw)
            helper = _DELEGATE_TITLE.match(title) is not None
            self._report(Progress("step", step_id=step_id, label=self._step_labels[step_id],
                                  helper=helper))  # fmt: skip
        outcome = _ACP_OUTCOMES.get(str(update.get("status") or ""))
        if outcome is not None:
            label = self._step_labels[step_id]
            self._report(Progress("step", step_id=step_id, label=label, outcome=outcome))

    def _on_request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method != "session/request_permission":
            raise LookupError(method)
        tool_call = params.get("toolCall") or {}
        options = params.get("options") or []
        call = _tool_call(tool_call)
        began = time.monotonic()
        decided = answer_tool(decide(self._mode, call, self._config.workdir), self._asker,
                              _ask(tool_call, call, self._config.workdir))  # fmt: skip
        if self._rpc is not None:
            self._rpc.extend(time.monotonic() - began)
        wanted = "allow" if decided.allow else "reject"
        for option in options:
            if str(option.get("kind", "")).startswith(wanted):
                return {"outcome": {"outcome": "selected", "optionId": option["optionId"]}}
        return {"outcome": {"outcome": "cancelled"}}

    def run_turn(
        self, text: str, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None = None
    ) -> TurnResult:
        rpc = self._rpc
        if rpc is None or not self.alive:
            raise TurnError("crashed", f"{self._spec.label} is not running")
        self._turn_text, self._sent_to, self._in_turn = [], set(), True
        self._earlier, self._last_update, self._turn_ended = [], "", False
        self._stopping = False
        self._progress, self._step_labels = on_progress, {}
        prompt = {"sessionId": self._session_ref, "prompt": [{"type": "text", "text": text}]}
        limits = Limits(idle_s=idle_s, cap_s=cap_s)
        try:
            self._use_wanted_model(rpc, limits)
            result = rpc.request("session/prompt", prompt, limits)
        except RpcError as e:
            raise TurnError("refused", e.message) from e
        except TurnError as e:
            if e.kind in ("idle", "cap") and self.alive:
                rpc.notify("session/cancel", {"sessionId": self._session_ref})
            raise
        finally:
            self._in_turn, self._progress = False, None
        stop = str(result.get("stopReason") or "end_turn")
        if stop == "cancelled" and self._stopping:
            raise TurnError("stopped", "stopped by you")
        if stop not in _OK_STOPS:
            raise TurnError("refused", f"{self._spec.label} stopped: {stop}")
        return TurnResult(
            text="".join(self._turn_text).strip(),
            earlier=tuple(self._earlier),
            session_ref=self._session_ref,
            sent_to=frozenset(self._sent_to),
        )

    def interrupt(self) -> None:
        rpc = self._rpc
        if rpc is None or not self._in_turn:
            return
        self._stopping = True
        try:
            rpc.notify("session/cancel", {"sessionId": self._session_ref})
        except TurnError:
            logger.debug("acp_cancel_after_exit", extra={"agent": self._spec.label})

    def stop(self) -> None:
        self._child.close_stdin()
        self._child.wait_exit(3.0)
        self._child.kill_tree()


__all__ = ["AcpRuntime"]
