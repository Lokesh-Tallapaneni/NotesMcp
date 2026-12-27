"""OpenCode kept in one session of its own ``opencode serve``, over HTTP and server-sent events.

A turn is one prompt; it ends at the session's ``session.execution.succeeded``, ``failed`` or
``interrupted`` event, and the reply is the last message with text. OpenCode asks before every
tool call (isolation.py makes it), and the agent's mode answers here, so a mode change needs no
restart. ``start`` proves that on the running version before the first turn (checked against
OpenCode 2.4.5).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from notesmcp.agent_sessions.process import PROCESS_RECORD, ChildProcess, agent_environment
from notesmcp.agent_sessions.runtime import (
    MCP_SERVER_NAME,
    ModelChoice,
    Progress,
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
from notesmcp.agent_sessions.runtimes._permissions import ToolCall, answer, decide
from notesmcp.agent_sessions.runtimes.opencode.isolation import (
    KEY_ENV,
    Home,
    foreign_settings,
    runs_commands,
)
from notesmcp.agent_sessions.runtimes.opencode.server import ApiError, OpenCodeServer
from notesmcp.agent_sessions.runtimes.opencode.signin import saved_providers
from notesmcp.agent_sessions.runtimes.opencode.spec import SPEC

logger = logging.getLogger(__name__)

# How OpenCode names this server's tools, and the permission each one asks for.
_OURS: Final = f"{MCP_SERVER_NAME}_"
_SEND_TOOL: Final = f"{_OURS}send_message"
# OpenCode's tools in the names ``step_label`` knows.
_TOOL_NAMES: Final = {"read": "Read", "edit": "Edit", "write": "Write", "shell": "Bash",
                      "glob": "Glob", "grep": "Grep", "webfetch": "Web fetch",
                      "websearch": "Web search"}  # fmt: skip
_ENDS: Final = frozenset(
    {"session.execution.succeeded", "session.execution.failed", "session.execution.interrupted"}
)
_STOPPED: Final = "stopped by you"
_TURN_OVER: Final = "The turn this belonged to has ended."
_UNREADABLE: Final = "NotesMCP could not read what this tool wants to do, so it was not allowed."
_NO_MODEL: Final = (
    f"{SPEC.label} has no model to use. Save a provider's API key with opencode auth login; "
    "browser sign-ins are not shared with agents."
)
_NOT_RUNNING: Final = f"{SPEC.label} is not running"
_KEYS_UNREADABLE: Final = (
    f"NotesMCP could not check your saved {SPEC.label} sign-ins just now, so it did not use the "
    "keys it had. Try again in a moment."
)
_KEY_TRIES: Final = 3
_KEY_WAIT_S: Final = 0.5
_SETTLE_S: Final = 10.0
_MODELS_S: Final = 5.0
_POLL_S: Final = 0.25


class OpenCodeRuntime:
    """One OpenCode session; see ``runtime.Runtime``."""

    def __init__(self, config: RuntimeConfig) -> None:
        self._config = config
        self._child = ChildProcess(record=config.state_dir / PROCESS_RECORD)
        self._server = OpenCodeServer(self._child)
        self._home = Home(config.state_dir)
        # Held to launch and to stop, so nothing launches once ``stop`` has been called.
        self._launching = threading.Lock()
        self._stopped = False
        # The person's provider keys this process was started with.
        self._providers: dict[str, Any] = {}
        self._session_ref = config.session_ref
        self._fork = config.fork_session
        self._mode = config.permission_mode
        # The mode the running server's tools were chosen for.
        self._started_mode = config.permission_mode
        self._models: tuple[ModelChoice, ...] = ()
        self._default_model: str | None = None
        self._model_wanted = config.model
        self._model_in_use: str | None = None
        self._asker: ToolAsker | None = None
        self._in_turn = False
        self._stopping = False
        # A run is going on in the session: ours, or one OpenCode began itself between turns.
        self._busy = False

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

    def models(self) -> tuple[ModelChoice, ...]:
        return self._models

    def switch(self, *, permission_mode: str, model: str | None) -> None:
        self._mode = permission_mode
        self._model_wanted = model

    def set_asker(self, asker: ToolAsker | None) -> None:
        self._asker = asker

    def start(self) -> None:
        self._start(None)

    def _start(self, turn: _Turn | None) -> None:
        cfg = self._config
        program = SPEC.require_program(cfg.program)
        self._providers = saved_providers() or {}
        with self._launching:
            if self._stopped:
                raise TurnError("crashed", _NOT_RUNNING)
            try:
                self._home.prepare()
            except OSError as e:  # a process that just ended can hold a file for a moment
                raise TurnError("crashed", f"{SPEC.label} could not start: {e}") from e
            if self._fork and not self._copy_session():
                logger.warning("opencode_fork_source_gone", extra={"session_id": self._session_ref})
                self._session_ref = None
            self._started_mode = self._mode
            self._server.launch(
                program,
                workdir=cfg.workdir,
                home=self._home,
                providers=self._providers,
                mode=self._started_mode,
            )
        self._server.connect(workdir=cfg.workdir, turn_left=turn.cap_left() if turn else None)
        if turn is not None:
            turn.heard()
            turn.check_cap()
        try:
            self._refuse_foreign_settings()
            self._connect_notesmcp()
            self._open_session()
            self._prove_it_asks()
            self._load_models(turn)
        except ApiError as e:
            raise TurnError("refused", f"{SPEC.label}: {e.message}") from e
        except (KeyError, TypeError) as e:
            raise TurnError("crashed", f"{SPEC.label} answered setup without {e}") from e

    def _refuse_foreign_settings(self) -> None:
        found = foreign_settings(self._server.call("GET", "/api/config"), self._home.config)
        if found is not None:
            raise TurnError(
                "refused",
                f"{SPEC.label} loaded {found}, which can change what this agent may do, "
                "so NotesMCP did not start it.",
            )

    def _copy_session(self) -> bool:
        try:
            return self._home.copy_from_owner(str(self._session_ref))
        except (OSError, sqlite3.Error) as e:
            # It is there, so starting without it would lose what was to be remembered.
            raise TurnError("crashed", f"{SPEC.label} could not copy the conversation: {e}") from e

    def _follow_changes(self, turn: _Turn) -> None:
        """Start again, resuming, when the person signed in or out since (a key they removed must
        not answer another message) or the mode went into or out of full access, which has other
        tools. The restart counts toward the turn's longest time."""
        now = saved_providers()
        for _ in range(_KEY_TRIES - 1):
            if now is not None or not self._providers:
                break
            time.sleep(_KEY_WAIT_S)
            now = saved_providers()
        if now is None and self._providers:
            # The keys it holds may be ones the person has removed.
            raise TurnError("refused", _KEYS_UNREADABLE)
        signed_in = now is not None and now != self._providers
        if not signed_in and runs_commands(self._mode) == runs_commands(self._started_mode):
            return
        logger.info(
            "opencode_restarts",
            extra={"session_id": self._session_ref, "sign_in_changed": signed_in},
        )
        self._server.stop()
        with self._launching:
            if self._stopped:
                raise TurnError("crashed", _NOT_RUNNING)
            self._child = ChildProcess(record=self._config.state_dir / PROCESS_RECORD)
            self._server = OpenCodeServer(self._child)
            self._busy = False
        try:
            self._start(turn)
        except BaseException:
            self._server.stop()
            raise
        turn.heard()
        turn.check_cap()

    def _connect_notesmcp(self) -> None:
        """Added over the API, so the agent's key is in no file, argument or variable."""
        config = {
            "type": "remote",
            "url": self._config.mcp_url,
            "headers": {"Authorization": f"Bearer {self._config.mcp_token}"},
            "oauth": False,
            # Its tools are the agent's own tools, not functions inside ``execute``.
            "codemode": False,
        }
        self._server.call("PUT", f"/api/experimental/mcp/{MCP_SERVER_NAME}", {"config": config})
        deadline = time.monotonic() + _SETTLE_S
        while True:
            servers = {s["name"]: s["status"] for s in self._server.call("GET", "/api/mcp")}
            others = sorted(servers.keys() - {MCP_SERVER_NAME})
            if others:
                raise TurnError("refused", f"{SPEC.label} loaded another MCP server, {others[0]}")
            status = servers[MCP_SERVER_NAME]
            if status["status"] == "connected":
                return
            if status["status"] != "pending" or time.monotonic() > deadline:
                logger.warning(
                    "opencode_mcp_not_connected",
                    extra={"status": status["status"], "error": status.get("error")},
                )
                return
            time.sleep(_POLL_S)

    def _open_session(self) -> None:
        session = self._saved_session()
        if session is None:
            session = self._server.call(
                "POST",
                "/api/session",
                # A title of its own saves the model call that would write one.
                {"title": "NotesMCP", "location": {"directory": str(self._config.workdir)}},
            )
        self._session_ref = str(session["id"])
        self._fork = False
        self._home.note_session(self._session_ref)
        self._model_in_use = _model_id(session.get("model"))
        # OpenCode's own folders, settings and key are its server's; commands get the person's.
        variables = agent_environment(without={KEY_ENV})
        self._session_call("PUT", "/environment", {"variables": variables})

    def _saved_session(self) -> dict[str, Any] | None:
        """The configured session (its copy when forking), or None when it is gone."""
        if self._session_ref is None:
            return None
        try:
            session: dict[str, Any] = self._session_call("GET", "")
        except ApiError as e:
            if e.status != 404:
                raise  # it may well be there: a new session would replace it for good
            logger.warning(
                "opencode_resume_failed",
                extra={"session_id": self._session_ref, "error": e.message},
            )
            return None
        # A turn cut off by a crash must not go on by itself; its message is sent again.
        self._session_call("POST", "/interrupt")
        if self._fork:
            session = self._session_call("POST", "/fork", {})
            self._session_ref = str(session["id"])
        workdir = self._config.workdir
        if Path(session["location"]["directory"]).resolve() != workdir.resolve():
            self._session_call("POST", "/move", {"directory": str(workdir)})
        return session

    def _prove_it_asks(self) -> None:
        """Refuse an OpenCode that would act without asking, or that offers commands outside full
        access (an update may read the settings in isolation.py another way): read-only and edit
        would then mean nothing."""
        wanted = {"edit": "ask", "shell": "ask" if runs_commands(self._started_mode) else "deny"}
        for action, effect in wanted.items():
            asked = self._session_call(
                "POST", "/permission", {"action": action, "resources": ["notesmcp-check"]}
            )
            if asked["effect"] == "ask":
                self._reply(str(asked["id"]), allow=False, reason=_TURN_OVER)
            if asked["effect"] == effect:
                continue
            raise TurnError(
                "refused",
                f"This version of {SPEC.label} would run commands without asking NotesMCP, "
                "so NotesMCP did not start it.",
            )

    def _load_models(self, turn: _Turn | None = None) -> None:
        """The models on offer, once the list stops changing: OpenCode fills it as it starts."""
        deadline = time.monotonic() + (_MODELS_S if turn is None else min(_MODELS_S, turn.left()))
        found = _models(self._limited(turn, "GET", "/api/model"))
        while time.monotonic() < deadline:
            time.sleep(_POLL_S)
            again = _models(self._limited(turn, "GET", "/api/model"))
            if again and again == found:
                break
            found = again
        self._models = found
        self._default_model = _model_id(self._limited(turn, "GET", "/api/model/default"))

    def _session_call(
        self, method: str, path: str, body: dict[str, Any] | None = None, **limits: float
    ) -> Any:
        return self._server.call(method, f"/api/session/{self._session_ref}{path}", body, **limits)

    def _use_wanted_model(self, turn: _Turn) -> None:
        """Change to the agent's model before the message, so an unknown one ends the turn in
        words before OpenCode starts answering it."""
        if not self._models:
            self._load_models(turn)
        if not self._models:
            raise TurnError("refused", _NO_MODEL)
        wanted = self._model_wanted
        target = wanted or (self._default_model if self._model_in_use else None)
        if target is None or target == self._model_in_use:
            return
        provider, _, model = target.partition("/")
        if target not in {m.id for m in self._models} or not model:
            raise TurnError("refused", f"{SPEC.label} cannot use the model {target}")
        chosen = {"model": {"providerID": provider, "id": model}}
        self._turn_call(turn, "POST", "/model", chosen)
        self._model_in_use = target

    def run_turn(
        self, text: str, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None = None
    ) -> TurnResult:
        if not self.alive:
            raise TurnError("crashed", _NOT_RUNNING)
        self._stopping, self._in_turn = False, True
        try:
            turn = _Turn(idle_s, cap_s, on_progress)
            self._follow_changes(turn)
            self._end_stale_run(turn)
            self._use_wanted_model(turn)
            turn.check()
            turn.message_id = self._send(turn, text)
            return self._read_turn(turn)
        except ApiError as e:
            raise TurnError("refused", f"{SPEC.label}: {e.message}") from e
        except (KeyError, TypeError) as e:
            raise TurnError("crashed", f"{SPEC.label} answered without {e}") from e
        finally:
            self._in_turn = False

    def _send(self, turn: _Turn, text: str) -> str:
        """Queue the message; its id marks where this turn begins in the events."""
        return str(self._turn_call(turn, "POST", "/prompt", {"text": text})["id"])

    def _turn_call(
        self, turn: _Turn | None, method: str, path: str, body: dict[str, Any] | None = None
    ) -> Any:
        return self._limited(turn, method, f"/api/session/{self._session_ref}{path}", body)

    def _limited(
        self, turn: _Turn | None, method: str, path: str, body: dict[str, Any] | None = None
    ) -> Any:
        """A call that may not outlast the turn it belongs to, when it belongs to one."""
        if turn is None:
            return self._server.call(method, path, body)
        try:
            return self._server.call(method, path, body, timeout=turn.left())
        except TurnError as e:
            if e.kind == "idle":
                turn.check()  # the limit that ran out names itself
            raise

    def _end_stale_run(self, turn: _Turn) -> None:
        """Clear what came since the last turn. A command that outlived it can start a run of its
        own when it ends; nobody would see its answer, so it is stopped and its asks refused."""
        deadline = time.monotonic() + _SETTLE_S
        interrupted = False
        while True:
            turn.check()
            event = self._server.next_event(timeout=_POLL_S if self._busy else 0)
            if event is not None:
                data = self._own(event)
                if event.get("type") == "permission.asked" and data is not None:
                    self._reply(str(data.get("id")), allow=False, reason=_TURN_OVER, turn=turn)
            elif not self._busy:
                return
            elif time.monotonic() > deadline:
                raise TurnError("crashed", f"{SPEC.label} did not stop its earlier work")
            if self._busy and not interrupted:
                interrupted = True
                self._turn_call(turn, "POST", "/interrupt")

    def _own(self, event: dict[str, Any]) -> dict[str, Any] | None:
        """The event's data when it is about this session, else None."""
        data = event.get("data")
        if not isinstance(data, dict):
            return None
        form = data.get("form")
        about = form if isinstance(form, dict) else data
        if about.get("sessionID") != self._session_ref:
            return None
        kind = event.get("type")
        if kind == "session.execution.started":
            self._busy = True
        elif kind in _ENDS:
            self._busy = False
        return data

    def _read_turn(self, turn: _Turn) -> TurnResult:
        while True:
            event = self._server.next_event(timeout=turn.left())
            if event is None:
                turn.check()
                continue
            data = self._own(event)  # first: an end must be noted even when the turn is over
            turn.check_cap()
            if data is None:
                continue
            turn.heard()
            kind = str(event.get("type"))
            if kind == "permission.asked":
                self._answer_tool(turn, data)
            elif kind == "form.created":
                # A question only a terminal could answer.
                self._turn_call(turn, "DELETE", f"/form/{data['form']['id']}")
            elif kind == "session.inbox.delivered" and data.get("inboxID") == turn.message_id:
                turn.begun = True
                if self._stopping:
                    # The person stopped it before there was a run to interrupt.
                    self._turn_call(turn, "POST", "/interrupt")
            elif kind == "session.retry.scheduled":
                self._retrying(turn, data.get("error") or {})
            elif kind in _ENDS:
                if turn.begun:
                    return self._ended(turn, kind, data)
            else:
                turn.progress(kind, data)

    def _ended(self, turn: _Turn, kind: str, data: dict[str, Any]) -> TurnResult:
        if self._stopping and kind != "session.execution.succeeded":
            raise TurnError("stopped", _STOPPED)
        if kind == "session.execution.failed":
            raise _failed(data.get("error") or {})
        if kind == "session.execution.interrupted":
            raise TurnError("refused", f"{SPEC.label} ended the turn: {data.get('reason')}")
        return TurnResult(
            text=turn.text(), session_ref=self._session_ref, sent_to=frozenset(turn.sent_to)
        )

    def _retrying(self, turn: _Turn, error: dict[str, Any]) -> None:
        """OpenCode waits and tries again by itself, except that a usage limit will not pass in
        the time a turn has."""
        turn.trouble = str(error.get("message") or "")
        failure = _failed(error)
        if failure.kind == "limited":
            self._turn_call(turn, "POST", "/interrupt")
            raise failure

    def _answer_tool(self, turn: _Turn, request: dict[str, Any]) -> None:
        """Answer a permission request from the agent's mode, or the person's word in ask mode;
        the time spent waiting for the person is added to the turn's."""
        request_id = str(request["id"])
        if not _is_readable(request):
            # In every mode: nobody can say what allowing it would allow.
            self._reply(request_id, allow=False, reason=_UNREADABLE, turn=turn)
            return
        call = _tool_call(request)
        decision = decide(self._mode, call, self._config.workdir)
        if decision == "ask" and not self._pending(turn, request_id):
            return  # refusing one of a message's calls ends its others
        began = time.monotonic()
        decided = answer(decision, self._asker, turn.ask(request, call))
        turn.paused(time.monotonic() - began)
        self._reply(request_id, allow=decided.allow, reason=decided.reason, turn=turn)

    def _pending(self, turn: _Turn, request_id: str) -> bool:
        try:
            self._turn_call(turn, "GET", f"/permission/{request_id}")
        except ApiError as e:
            if e.status == 404:
                return False
            raise
        return True

    def _reply(
        self, request_id: str, *, allow: bool, reason: str, turn: _Turn | None = None
    ) -> None:
        # Never "always": that would save a rule. A refusal always carries a message, since one
        # without ends the turn instead of telling the agent.
        body = (
            {"decision": "once"}
            if allow
            else {"decision": "reject", "message": reason or "The person refused this."}
        )
        try:
            self._turn_call(turn, "POST", f"/permission/{request_id}/reply", body)
        except ApiError as e:
            if e.status != 404:  # settled meanwhile, by an interrupt or another refusal
                raise

    def interrupt(self) -> None:
        if not self._in_turn:
            return
        self._stopping = True
        try:
            self._session_call("POST", "/interrupt")
        except (ApiError, TurnError):
            logger.debug("opencode_interrupt_failed", exc_info=True)

    def stop(self) -> None:
        with self._launching:
            self._stopped = True
        self._server.stop()


@dataclass(slots=True)
class _Tool:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    label: str = ""


class _Turn:
    """One turn's limits, and what its events have said so far."""

    def __init__(self, idle_s: float, cap_s: float, sink: ProgressSink | None) -> None:
        self._idle_s, self._cap_s, self._sink = idle_s, cap_s, sink
        now = time.monotonic()
        self._quiet_at, self._deadline = now + idle_s, now + cap_s
        self.message_id = ""
        # Its message reached the agent: an end before that belongs to an earlier run.
        self.begun = False
        self.sent_to: set[str] = set()
        # What the provider last said when a request failed and is being tried again.
        self.trouble = ""
        self._tools: dict[tuple[str, str], _Tool] = {}
        self._texts: dict[str, list[str]] = {}

    def left(self) -> float:
        return max(0.0, min(self._quiet_at, self._deadline) - time.monotonic())

    def cap_left(self) -> float:
        return max(0.0, self._deadline - time.monotonic())

    def heard(self) -> None:
        self._quiet_at = time.monotonic() + self._idle_s

    def paused(self, seconds: float) -> None:
        """Time spent waiting for the person does not count against the turn."""
        self._deadline += seconds
        self.heard()

    def check(self) -> None:
        self.check_cap()
        if time.monotonic() >= self._quiet_at:
            raise TurnError("idle", f"no output for {self._idle_s:.0f} s{self._why()}")

    def check_cap(self) -> None:
        """Events still waiting to be handled do not put the end off."""
        if time.monotonic() >= self._deadline:
            raise TurnError("cap", f"the turn ran longer than {self._cap_s:.0f} s{self._why()}")

    def _why(self) -> str:
        return f" ({self.trouble})" if self.trouble else ""

    def text(self) -> str:
        """The last message that has text: earlier ones only introduced tool calls."""
        return "".join(list(self._texts.values())[-1]) if self._texts else ""

    def progress(self, kind: str, data: dict[str, Any]) -> None:
        message = str(data.get("assistantMessageID") or "")
        key = (message, str(data.get("id") or ""))
        if kind == "session.text.delta" and data.get("delta"):
            self._report(Progress("text", text=str(data["delta"])))
        elif kind == "session.reasoning.delta" and data.get("delta"):
            self._report(Progress("thinking", text=str(data["delta"])))
        elif kind == "session.text.ended" and data.get("text"):
            self._texts.setdefault(message, []).append(str(data["text"]))
        elif kind == "session.tool.input.started":
            self._tools[key] = _Tool(str(data.get("name") or ""))
        elif kind == "session.tool.called" and key in self._tools:
            tool = self._tools[key]
            given = data.get("input")
            tool.args = given if isinstance(given, dict) else {}
            tool.label = _label(tool)
            self._step(key, tool, "running")
        elif kind in ("session.tool.success", "session.tool.failed") and key in self._tools:
            tool = self._tools[key]
            tool.label = tool.label or _label(tool)
            done = kind == "session.tool.success"
            if done and tool.name == _SEND_TOOL and tool.args.get("to_prefix"):
                self.sent_to.add(str(tool.args["to_prefix"]))
            self._step(key, tool, "done" if done else "failed")

    def _step(self, key: tuple[str, str], tool: _Tool, outcome: StepOutcome) -> None:
        # A provider may number its calls from one again in each message.
        self._report(Progress("step", step_id=":".join(key), label=tool.label, outcome=outcome))

    def _report(self, progress: Progress) -> None:
        if self._sink is not None:
            self._sink(progress)

    def ask(self, request: dict[str, Any], call: ToolCall) -> ToolAsk:
        """What the person is asked: the whole command, or the paths or address it touches."""
        action = str(request.get("action") or "")
        resources = "\n".join(_resources(request))
        source = request.get("source")
        origin = source if isinstance(source, dict) else {}
        tool = self._tools.get((str(origin.get("messageID")), str(origin.get("id"))))
        if action == "external_directory":
            return ToolAsk(f"Use files in {', '.join(call.paths) or 'another folder'}", resources)
        if tool is None:
            tool = _Tool(action, {"command": resources} if action == "shell" else {})
        detail = "\n".join(call.paths) or resources
        if action == "shell":
            detail = str(tool.args.get("command") or resources)
            if tool.args.get("workdir"):
                detail += f"\n(in {tool.args['workdir']})"
        return ToolAsk(ask_label(_label(tool)), detail)


def _label(tool: _Tool) -> str:
    if tool.name.startswith(_OURS):
        return step_label(f"mcp__{MCP_SERVER_NAME}__{tool.name[len(_OURS) :]}", {})
    return step_label(_TOOL_NAMES.get(tool.name, tool.name) or "Tool", tool.args)


def _is_readable(request: dict[str, Any]) -> bool:
    """Whether a request says, in text, what it wants to do and to what (which may be nothing)."""
    action, about = request.get("action"), request.get("resources")
    return (
        isinstance(action, str)
        and bool(action)
        and isinstance(about, list)
        and all(isinstance(r, str) and r for r in about)
    )


def _resources(request: dict[str, Any]) -> tuple[str, ...]:
    return tuple(request["resources"])


def _tool_call(request: dict[str, Any]) -> ToolCall:
    """An OpenCode permission request as the permission policy sees it."""
    action, resources = str(request["action"]), _resources(request)
    if not resources:
        return ToolCall(kind="other")
    if action.startswith(_OURS):
        return ToolCall(kind="other", notesmcp=True)
    if action == "edit":
        return ToolCall(kind="edit", paths=resources)
    if action == "read":
        return ToolCall(kind="read", paths=resources)
    if action == "external_directory":
        # Asked before the tool's own request; "<folder>/*" stands for the folder.
        return ToolCall(kind="read", paths=tuple(_folder(r) for r in resources))
    if action in ("glob", "grep"):
        given = request.get("metadata")
        about = given if isinstance(given, dict) else {}
        where = about.get("path") or about.get("root")
        if not isinstance(where, str):
            return ToolCall(kind="read")
        # A glob pattern can reach out of the folder; a grep pattern is text, not a path.
        return ToolCall(kind="read", paths=(where, *(resources if action == "glob" else ())))
    return ToolCall(kind="other")


def _folder(resource: str) -> str:
    """The folder an ``external_directory`` request is about, a drive's root kept as one
    ("C:" alone is the folder in use there); a bare "*" could be any, so it is the root."""
    folder = resource.removesuffix("*").removesuffix("/")
    return f"{folder}/" if not folder or folder.endswith(":") else folder


def _failed(error: dict[str, Any]) -> TurnError:
    """The provider's own sentence, ``limited`` when it is about the account's usage."""
    message = str(error.get("message") or "the turn failed")
    wait = error.get("retryAfterMs")
    resume_at = datetime.now(UTC) + timedelta(milliseconds=wait) if isinstance(wait, int) else None
    if error.get("type") == "provider.quota":
        return TurnError("limited", message, resume_at=resume_at)
    return limited_error(message, resume_at) or TurnError("refused", message)


def _model_id(model: object) -> str | None:
    """A model as ``provider/id``, the way OpenCode's own settings write it."""
    if not isinstance(model, dict) or not model.get("id") or not model.get("providerID"):
        return None
    return f"{model['providerID']}/{model['id']}"


def _models(listed: object) -> tuple[ModelChoice, ...]:
    """The enabled models of ``GET /api/model``."""
    return tuple(
        ModelChoice(id=model_id, name=str(m.get("name") or model_id),
                    description=str(m.get("providerID")))
        for m in (listed if isinstance(listed, list) else [])
        if (model_id := _model_id(m)) is not None and m.get("enabled")
    )  # fmt: skip


__all__ = ["OpenCodeRuntime"]
