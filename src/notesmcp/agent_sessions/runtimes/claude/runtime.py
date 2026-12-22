"""Claude Code kept in one process: ``claude -p --input-format stream-json``.

Each turn is one user message written to stdin; the turn ends at the ``result`` event. The
session id comes with the events and resumes the conversation after a restart (``--resume``).
``--include-partial-messages`` adds ``stream_event`` lines: the answer and thinking in pieces.
An ``interrupt`` control request ends the running turn with an error result and keeps the
process and session (checked against Claude Code 2.1.348). ``initialize`` lists the account's
models and ``set_model`` changes the model for the next turn, in the same session.

Helper agents (the Agent tool) run inside the turn: ``CLAUDE_CODE_DISABLE_BACKGROUND_TASKS``
keeps Claude Code from moving them to the background, where they would outlive the turn, ask for
tools nobody answers and print results into the next one. A helper's own tool calls carry
``parent_tool_use_id``; ``task_started`` and ``task_notification`` say what it is for and how it
ended, and its permission questions name it by ``agent_id`` (its task id). Its text is not in
the stream, so only the agent's own answer is the reply (checked against Claude Code 2.1.349).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from notesmcp.agent_sessions.process import PROCESS_RECORD, ChildExitedError, ChildProcess
from notesmcp.agent_sessions.runtime import (
    HELPER_TOOLS,
    MCP_SERVER_NAME,
    ModelChoice,
    Progress,
    ProgressKind,
    ProgressSink,
    RuntimeConfig,
    StepOutcome,
    ToolAsk,
    ToolAsker,
    TurnError,
    TurnResult,
    ask_label,
    limited_error,
    step_label,
)
from notesmcp.agent_sessions.runtimes._permissions import ToolCall, ToolKind, decide
from notesmcp.agent_sessions.runtimes._permissions import answer as answer_tool
from notesmcp.agent_sessions.runtimes.claude.spec import SPEC
from notesmcp.core.secure_file import private_dir, write_private

logger = logging.getLogger(__name__)

# Claude Code asks this process (``can_use_tool``) before each tool it would ask a person about;
# the agent's mode answers, so a mode change needs no restart.
_PERMISSION_FLAGS: Final = ("--permission-mode", "default", "--permission-prompt-tool", "stdio",
                            "--allowedTools", f"mcp__{MCP_SERVER_NAME}")  # fmt: skip
# No user, project or local settings file and no hooks: their allow rules would let tools run
# that the agent's mode never sees, and a hook runs a command on every tool call.
_ISOLATED_SETTINGS: Final = ("--setting-sources", "",
                             "--settings", json.dumps({"disableAllHooks": True}))  # fmt: skip
_READ_TOOLS: Final = frozenset({"Read", "Grep", "Glob", "LS", "NotebookRead"})
_EDIT_TOOLS: Final = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
_PATH_KEYS: Final = ("file_path", "notebook_path", "path")
# Searches without a ``path`` run in Claude's working folder, which is the agent's own.
_SEARCH_TOOLS: Final = frozenset({"Grep", "Glob", "LS"})
_INIT_ID: Final = "notesmcp-init"
_SEND_TOOL: Final = f"mcp__{MCP_SERVER_NAME}__send_message"
_DELTAS: Final[dict[str, tuple[ProgressKind, str]]] = {
    "text_delta": ("text", "text"),
    "thinking_delta": ("thinking", "thinking"),
}
_GRACE_S: Final = 3.0
_INIT_S: Final = 60.0
_STOPPED: Final = "stopped by you"
_DETAIL_CHARS: Final = 2000
# Helpers run inside the turn, so the turn ends only when they have (see the module docstring).
_FOREGROUND_HELPERS: Final = {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}
_HELPER_ENDS: Final[dict[str, StepOutcome]] = {
    "completed": "done", "failed": "failed", "stopped": "stopped",
}  # fmt: skip


class ClaudeRuntime:
    """One Claude Code session; see ``runtime.Runtime``."""

    def __init__(self, config: RuntimeConfig) -> None:
        self._config = config
        self._child = ChildProcess(record=config.state_dir / PROCESS_RECORD)
        self._session_ref = config.session_ref
        self._fork = config.fork_session
        self._in_turn = False
        self._stopping = False
        self._requests = 0
        self._mode = config.permission_mode
        self._models: tuple[ModelChoice, ...] = ()
        # Started with ``--model``; a change is sent before the next message.
        self._model_wanted = config.model
        self._model_in_use = config.model
        self._asker: ToolAsker | None = None
        # This turn's helpers by task id: what each is for, to name it when it asks for a tool.
        self._helpers: dict[str, str] = {}

    @property
    def session_ref(self) -> str | None:
        return self._session_ref

    @property
    def alive(self) -> bool:
        return self._child.alive

    @property
    def pid(self) -> int | None:
        return self._child.pid

    def forks_on_start(self) -> bool:
        return self._fork

    def _program(self) -> tuple[str, ...]:
        return SPEC.require_program(self._config.program)

    def _mcp_config_file(self) -> str:
        cfg = self._config
        path = private_dir(cfg.state_dir) / "claude-mcp.json"
        server = {
            "type": "http",
            "url": cfg.mcp_url,
            "headers": {"Authorization": f"Bearer {cfg.mcp_token}"},
        }
        # It carries the agent's key.
        write_private(path, json.dumps({"mcpServers": {MCP_SERVER_NAME: server}}))
        return str(path)

    def _argv(self) -> list[str]:
        cfg = self._config
        argv = [*self._program(), "-p", "--input-format", "stream-json",
                "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                "--mcp-config", self._mcp_config_file(), "--strict-mcp-config",
                *_PERMISSION_FLAGS, *_ISOLATED_SETTINGS]  # fmt: skip
        if cfg.model:
            argv += ["--model", cfg.model]
        if self._session_ref:
            argv += ["--resume", self._session_ref]
            if self._fork:
                # Claude Code gives the copy a new id, reported with the first events.
                argv.append("--fork-session")
        return argv

    def start(self) -> None:
        argv = self._argv()
        try:
            self._child.start(argv, cwd=self._config.workdir, extra_env=_FOREGROUND_HELPERS)
        except OSError as e:
            raise TurnError("crashed", f"could not start {argv[0]}: {e}") from e
        self._models = self._initialize()

    def _initialize(self) -> tuple[ModelChoice, ...]:
        """Open the control channel; its answer lists the models this account can use."""
        answer = self._control(_INIT_ID, {"subtype": "initialize"})
        return _claude_models(answer.get("response"))

    def _control(self, request_id: str, request: dict[str, Any]) -> dict[str, Any]:
        """Send a control request between turns and wait for its answer."""
        self._send_control(request_id, request)
        deadline = time.monotonic() + _INIT_S
        while (left := deadline - time.monotonic()) > 0:
            try:
                line = self._child.read_line(timeout=left)
            except ChildExitedError as e:
                raise TurnError("crashed", _exit_text(e)) from e
            event = _event(line) if line is not None else None
            if event is not None and event.get("type") == "control_response":
                answer = event.get("response") or {}
                if answer.get("request_id") == request_id:
                    return dict(answer)
        raise TurnError("crashed", f"{SPEC.label} did not answer for {_INIT_S:.0f} s")

    def models(self) -> tuple[ModelChoice, ...]:
        return self._models

    def switch(self, *, permission_mode: str, model: str | None) -> None:
        self._mode = permission_mode
        self._model_wanted = model

    def set_asker(self, asker: ToolAsker | None) -> None:
        self._asker = asker

    def _send_control(self, request_id: str, request: dict[str, Any]) -> None:
        line = {"type": "control_request", "request_id": request_id, "request": request}
        try:
            self._child.write_line(json.dumps(line))
        except ChildExitedError as e:
            raise TurnError("crashed", _exit_text(e)) from e

    def _use_wanted_model(self) -> None:
        """Change to the agent's model before the message, so a refusal ends the turn in words
        before Claude Code starts answering it."""
        wanted = self._model_wanted
        if wanted == self._model_in_use:
            return
        self._requests += 1
        model = wanted or "default"
        answer = self._control(
            f"notesmcp-{self._requests}", {"subtype": "set_model", "model": model}
        )
        if answer.get("subtype") == "error":
            reason = f"{SPEC.label} cannot use the model {model}: {answer.get('error')}"
            raise TurnError("refused", reason)
        # What this request sent: a change made meanwhile stays wanted for the next turn.
        self._model_in_use = wanted

    def _answer_tool(self, event: dict[str, Any]) -> float:
        """Answer ``can_use_tool`` from the agent's mode, or the person's word in ask mode;
        returns the seconds spent waiting for the person."""
        request = event.get("request") or {}
        given = request.get("input")
        args: dict[str, Any] = given if isinstance(given, dict) else {}
        name = str(request.get("tool_name") or "")
        call = _tool_call(name, args)
        began = time.monotonic()
        label = ask_label(step_label(name, args))
        helper = self._helpers.get(str(request.get("agent_id") or ""))
        if helper:
            label = f"{label} (helper: {helper})"
        ask = ToolAsk(label, _detail(args, call))
        decided = answer_tool(decide(self._mode, call, self._config.workdir), self._asker, ask)
        if decided.allow:
            answer: dict[str, Any] = {"behavior": "allow", "updatedInput": args}
        else:
            answer = {"behavior": "deny", "message": decided.reason}
        reply = {
            "type": "control_response",
            "response": {
                "subtype": "success",
                "request_id": event.get("request_id"),
                "response": answer,
            },
        }
        try:
            self._child.write_line(json.dumps(reply))
        except ChildExitedError as e:
            raise TurnError("crashed", _exit_text(e)) from e
        return time.monotonic() - began

    def run_turn(
        self, text: str, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None = None
    ) -> TurnResult:
        message = {"type": "user", "message": {"role": "user", "content": text}}
        self._stopping, self._in_turn = False, True
        self._helpers = {}
        try:
            self._drop_stale_output()
            self._use_wanted_model()
            try:
                self._child.write_line(json.dumps(message))
            except ChildExitedError as e:
                raise TurnError("crashed", _exit_text(e)) from e
            return self._read_turn(idle_s=idle_s, cap_s=cap_s, on_progress=on_progress)
        finally:
            self._in_turn = False

    def _drop_stale_output(self) -> None:
        """Clear what Claude Code printed after the last turn ended, so this turn never takes an
        old ``result`` as its answer; a tool question from then is refused, since its turn is
        over and nobody would see the answer."""
        while True:
            try:
                line = self._child.read_line(timeout=0)
            except ChildExitedError as e:
                raise TurnError("crashed", _exit_text(e)) from e
            if line is None:
                return
            event = _event(line)
            if event is None:
                continue
            logger.warning(
                "claude_output_after_turn",
                extra={"type": event.get("type"), "subtype": event.get("subtype")},
            )
            request = event.get("request") or {}
            if event.get("type") == "control_request" and request.get("subtype") == "can_use_tool":
                self._deny_stale(event)

    def _deny_stale(self, event: dict[str, Any]) -> None:
        refusal = {"behavior": "deny", "message": "The turn this belonged to has ended."}
        reply = {
            "type": "control_response",
            "response": {
                "subtype": "success",
                "request_id": event.get("request_id"),
                "response": refusal,
            },
        }
        try:
            self._child.write_line(json.dumps(reply))
        except ChildExitedError as e:
            raise TurnError("crashed", _exit_text(e)) from e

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
                # The copy exists now: a restart resumes it rather than copying again.
                self._fork = False
            kind = event.get("type")
            if kind == "control_request":
                if (event.get("request") or {}).get("subtype") == "can_use_tool":
                    # Time spent waiting for the person does not count against the turn.
                    deadline += self._answer_tool(event)
            elif kind == "rate_limit_event":
                limit = _Limit.read(event.get("rate_limit_info"))
            elif kind == "stream_event":
                steps.delta(event.get("event") or {})
            elif kind == "assistant":
                sent_to.update(_send_targets(event))
                steps.started(_blocks(event, "tool_use"), _parent(event))
            elif kind == "user":
                steps.ended(_blocks(event, "tool_result"))
            elif kind == "system" and event.get("subtype") == "task_started":
                self._helper_started(event)
            elif kind == "system" and event.get("subtype") == "task_notification":
                steps.helper_ended(event)
            elif kind == "result":
                if self._helpers_open(steps):
                    # Only a helper moved to the background could still run; its output is
                    # dropped before the next turn.
                    logger.warning("claude_turn_ended_with_helpers_running")
                if event.get("is_error") and self._stopping:
                    raise TurnError("stopped", _STOPPED)
                if event.get("is_error"):
                    raise _turn_error(str(event.get("result") or event.get("subtype")), limit)
                return TurnResult(
                    text=str(event.get("result") or ""),
                    session_ref=self._session_ref,
                    sent_to=frozenset(sent_to),
                )

    def _helper_started(self, event: dict[str, Any]) -> None:
        task = event.get("task_id")
        if event.get("task_type") == "local_agent" and isinstance(task, str):
            self._helpers[task] = " ".join(str(event.get("description") or "").split())

    @staticmethod
    def _helpers_open(steps: _Steps) -> bool:
        return steps.helpers_running() > 0

    def interrupt(self) -> None:
        if not self._in_turn:
            return
        self._stopping = True
        self._requests += 1
        try:
            self._send_control(f"notesmcp-{self._requests}", {"subtype": "interrupt"})
        except TurnError:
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


def _tool_call(name: str, args: dict[str, Any]) -> ToolCall:
    """A Claude Code tool call as the permission policy sees it."""
    paths = tuple(str(args[k]) for k in _PATH_KEYS if isinstance(args.get(k), str) and args[k])
    if name in _SEARCH_TOOLS and not paths:
        paths = (".",)
    pattern = args.get("pattern")
    if name == "Glob" and isinstance(pattern, str) and pattern:
        paths = (*paths, pattern)  # an absolute or ../ pattern reaches out of the folder
    kind: ToolKind = "read" if name in _READ_TOOLS else "edit" if name in _EDIT_TOOLS else "other"
    return ToolCall(kind=kind, paths=paths, notesmcp=name.startswith(f"mcp__{MCP_SERVER_NAME}__"))


def _detail(args: dict[str, Any], call: ToolCall) -> str:
    """What the person needs to judge a tool call: the whole command, else the paths."""
    command = args.get("command")
    if isinstance(command, str) and command:
        return command[:_DETAIL_CHARS]
    return "\n".join(call.paths)


def _claude_models(answer: object) -> tuple[ModelChoice, ...]:
    """The ``models`` of the ``initialize`` answer."""
    found = answer.get("models") if isinstance(answer, dict) else None
    return tuple(
        ModelChoice(id=str(m["value"]), name=str(m.get("displayName") or m["value"]),
                    description=str(m.get("description") or ""))
        for m in found or []
        if isinstance(m, dict) and m.get("value")
    )  # fmt: skip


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
        # Helper steps (Agent tool calls) and how each ended, once it has.
        self._helpers: dict[str, StepOutcome] = {}

    def delta(self, stream_event: dict[str, Any]) -> None:
        if self._sink is None or stream_event.get("type") != "content_block_delta":
            return
        delta = stream_event.get("delta") or {}
        found = _DELTAS.get(str(delta.get("type")))
        if found is not None and delta.get(found[1]):
            kind, field = found
            self._sink(Progress(kind, text=str(delta[field])))

    def started(self, tool_uses: list[dict[str, Any]], parent: str = "") -> None:
        """Tool calls starting: the agent's own, or a helper's when ``parent`` names it."""
        for block in tool_uses:
            step_id = str(block.get("id") or "")
            if not step_id or step_id in self._labels:
                continue
            name = str(block.get("name") or "")
            given = block.get("input")
            label = step_label(name, given if isinstance(given, dict) else {})
            self._labels[step_id] = label
            helper = name in HELPER_TOOLS
            if helper:
                self._helpers[step_id] = "running"
            if self._sink is not None:
                self._sink(
                    Progress("step", step_id=step_id, label=label, helper=helper, parent=parent)
                )

    def ended(self, tool_results: list[dict[str, Any]]) -> None:
        for block in tool_results:
            step_id = str(block.get("tool_use_id") or "")
            if step_id not in self._labels:
                continue
            outcome: StepOutcome = "failed" if block.get("is_error") else "done"
            if step_id in self._helpers:
                if self._helpers[step_id] != "running":
                    continue  # its task_notification already said how it ended
                self._helpers[step_id] = outcome
            self._send_end(step_id, outcome)

    def helper_ended(self, event: dict[str, Any]) -> None:
        """A helper's ``task_notification``: it finished, failed or was stopped."""
        step_id = str(event.get("tool_use_id") or "")
        outcome = _HELPER_ENDS.get(str(event.get("status")))
        if step_id not in self._helpers or outcome is None:
            return
        self._helpers[step_id] = outcome
        self._send_end(step_id, outcome)

    def helpers_running(self) -> int:
        return sum(1 for outcome in self._helpers.values() if outcome == "running")

    def _send_end(self, step_id: str, outcome: StepOutcome) -> None:
        if self._sink is not None:
            self._sink(
                Progress("step", step_id=step_id, label=self._labels[step_id], outcome=outcome)
            )


def _parent(event: dict[str, Any]) -> str:
    """The helper step (its Agent tool call) an event belongs to, or "" for the agent's own."""
    parent = event.get("parent_tool_use_id")
    return parent if isinstance(parent, str) else ""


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
