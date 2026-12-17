"""The contract every agent runtime (Claude Code, Codex, ACP agents) implements.

A runtime owns one long-lived session. ``run_turn`` blocks until the agent finishes the turn or
the supervisor's limits end it; the supervisor calls it through ``asyncio.to_thread``. Each
runtime lives in ``runtimes/<name>/`` and declares a ``RuntimeSpec`` as ``SPEC`` in its
``spec.py``; this module imports only the standard library so a spec stays light to discover.
"""

from __future__ import annotations

import re
import shutil
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Literal, Protocol, runtime_checkable

PERMISSION_MODES: Final[tuple[str, ...]] = ("read-only", "edit", "ask", "full")
# "ask" needs a runtime that can put a tool call to the person (``RuntimeCapability.ASK``).
ASK_MODE: Final = "ask"
# The name the runtimes give this server among their MCP servers.
MCP_SERVER_NAME: Final[str] = "notesmcp"

# ``stopped``: the person stopped the turn and the session lives on.
TurnErrorKind = Literal["idle", "cap", "crashed", "refused", "limited", "stopped"]
ProgressKind = Literal["text", "thinking", "step"]
# ``stopped``: still running when its turn ended (the person stopped it, or a limit did).
StepOutcome = Literal["running", "done", "failed", "stopped"]

_COMMAND_CHARS: Final = 60
_PATH_KEYS: Final = ("file_path", "notebook_path", "path")
_EDIT_TOOLS: Final = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
_SEARCH_TOOLS: Final = frozenset({"Grep", "Glob"})
# Claude Code's tool that starts a helper agent (a subagent); "Task" before 2.1.
HELPER_TOOLS: Final = frozenset({"Agent", "Task"})
_MCP_PREFIX: Final = f"mcp__{MCP_SERVER_NAME}__"


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    workdir: Path
    state_dir: Path
    permission_mode: str
    mcp_url: str
    mcp_token: str
    model: str | None = None
    session_ref: str | None = None
    # Start as a new session holding a copy of ``session_ref`` (needs ``RuntimeCapability.FORK``).
    fork_session: bool = False
    # argv prefix that starts the runtime; None means the installed program.
    program: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class TurnResult:
    text: str
    session_ref: str | None
    # Prefixes the agent messaged itself during the turn, through this server's send_message.
    sent_to: frozenset[str] = frozenset()
    # Answers to turns the agent ran on its own before this one (Hermes reports a background
    # helper's result that way), oldest first; each is posted as a message of its own.
    earlier: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Progress:
    """One piece of a running turn: answer text, thinking, or a step starting or ending.

    A step is one of the agent's tool calls, or a helper agent it started (``helper``); a
    helper's own tool calls name it as their ``parent``.
    """

    kind: ProgressKind
    text: str = ""
    step_id: str = ""
    label: str = ""
    outcome: StepOutcome = "running"
    helper: bool = False
    parent: str = ""


# Called on the runtime's own thread while ``run_turn`` blocks.
ProgressSink = Callable[[Progress], None]


def step_label(tool: str, args: Mapping[str, Any]) -> str:
    """A short label for a tool call from its name and main argument, never its input or output.

    ``tool`` uses Claude Code's names (Read, Edit, Bash, Grep, ``mcp__notesmcp__<tool>``); the
    other runtimes map their own kinds onto them.
    """
    if tool.startswith(_MCP_PREFIX):
        return f"NotesMCP: {tool[len(_MCP_PREFIX) :]}"
    if tool in HELPER_TOOLS:
        about = " ".join(str(args.get("description") or "").split())
        return f"Helper: {about}" if about else "Helper"
    path = next((str(args[k]) for k in _PATH_KEYS if args.get(k)), "")
    if tool == "Read":
        return f"Read {path}" if path else "Read"
    if tool in _EDIT_TOOLS:
        return f"Edited {path}" if path else "Edited a file"
    if tool == "Bash":
        command = args.get("command")
        text = " ".join(command) if isinstance(command, list) else str(command or "")
        text = " ".join(text.split())
        if len(text) > _COMMAND_CHARS:
            text = text[: _COMMAND_CHARS - 1] + "…"
        return f"Ran {text}" if text else "Ran a command"
    if tool in _SEARCH_TOOLS:
        pattern = args.get("pattern") or args.get("query")
        return f"Searched {pattern}" if pattern else "Searched"
    return tool


_PRESENT: Final = (("Edited ", "Edit "), ("Ran ", "Run "), ("Searched", "Search"))


def ask_label(step: str) -> str:
    """A step label worded as what it would do ("Run npm test"), for asking before it runs."""
    for done, doing in _PRESENT:
        if step.startswith(done):
            return doing + step[len(done) :]
    return {"Edited a file": "Edit a file", "Ran a command": "Run a command"}.get(step, step)


class TurnError(Exception):
    """A turn that did not finish: silent too long, over the cap, crashed, refused, refused
    because the account hit its usage limit (``limited``, with ``resume_at`` when it is known),
    or stopped by the person (``stopped``, with the ``partial`` answer written by then)."""

    def __init__(
        self,
        kind: TurnErrorKind,
        message: str,
        *,
        resume_at: datetime | None = None,
        partial: str = "",
        final: bool = False,
    ) -> None:
        self.kind: TurnErrorKind = kind
        self.message = message
        self.resume_at = resume_at
        self.partial = partial
        # True when trying the turn again would only repeat it (its helpers' work is lost).
        self.final = final
        super().__init__(f"{kind}: {message}")


# How each CLI words a usage limit when it gives nothing structured; Claude Code's older form
# ends in "|<epoch seconds>" of the reset.
_LIMIT_WORDS: Final = re.compile(
    r"usage limit|hit your (?:usage )?limit|limit reached|out of (?:usage|credits)", re.IGNORECASE
)
_RESET_EPOCH: Final = re.compile(r"\|(\d{10})\b")


def limited_error(message: str, resume_at: datetime | None = None) -> TurnError | None:
    """A ``limited`` error for ``message`` when it words a usage limit, else None."""
    if not _LIMIT_WORDS.search(message):
        return None
    epoch = _RESET_EPOCH.search(message)
    if resume_at is None and epoch is not None:
        resume_at = datetime.fromtimestamp(int(epoch.group(1)), UTC)
    return TurnError("limited", _RESET_EPOCH.sub("", message).strip(), resume_at=resume_at)


class Runtime(Protocol):
    @property
    def session_ref(self) -> str | None: ...

    @property
    def alive(self) -> bool: ...

    @property
    def pid(self) -> int | None:
        """The session's process, whose tree its CPU and memory readings cover."""

    def start(self) -> None:
        """Start (or resume) the session; raises ``TurnError('crashed')`` if it cannot."""

    def run_turn(
        self, text: str, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None = None
    ) -> TurnResult:
        """Send one message and wait for the turn to end, reporting progress as it comes."""

    def stop(self) -> None:
        """End the session and kill its process tree."""


class RuntimeCapability(StrEnum):
    """What a runtime can do beyond the base contract; its spec declares each one."""

    # Stop the running turn and keep the session (``Interruptible``).
    INTERRUPT = "interrupt"
    # List the provider's models and change the mode or model without a restart (``Switchable``).
    SWITCH = "switch"
    # Put a tool call the mode does not settle to the person, in "ask" mode (``AsksPerson``).
    ASK = "ask"
    # Start a new session from a copy of a saved one, so a conversation remembers (``Forkable``).
    FORK = "fork"


@runtime_checkable
class Interruptible(Protocol):
    def interrupt(self) -> None:
        """Stop the running turn, keeping the session: ``run_turn`` then raises
        ``TurnError('stopped')``. Called from another thread; does nothing between turns."""


@dataclass(frozen=True, slots=True)
class ModelChoice:
    """One model the provider offers, as its own list names it."""

    id: str
    name: str
    description: str = ""


@runtime_checkable
class Switchable(Protocol):
    def models(self) -> tuple[ModelChoice, ...]:
        """The models the provider offered when the session started; empty when it lists none."""

    def switch(self, *, permission_mode: str, model: str | None) -> None:
        """Use this mode for the next tool call and this model (None: the provider's default)
        from the next turn, in the same session. Called from another thread."""


@dataclass(frozen=True, slots=True)
class ToolAsk:
    """A tool call put to the person: a short label and what exactly it would do."""

    label: str
    # The full command, or the paths it touches; empty when the label says it all.
    detail: str = ""


@dataclass(frozen=True, slots=True)
class ToolAnswer:
    allow: bool
    # Told to the agent when it is refused.
    reason: str = ""


# Called on the runtime's turn thread; blocks until the person answers or the wait ends.
ToolAsker = Callable[[ToolAsk], ToolAnswer]


@runtime_checkable
class AsksPerson(Protocol):
    def set_asker(self, asker: ToolAsker | None) -> None:
        """Who answers the tool calls "ask" mode does not settle; None refuses them."""


@runtime_checkable
class Forkable(Protocol):
    def forks_on_start(self) -> bool:
        """Whether ``start`` makes a copy of the configured session instead of resuming it."""


# Each capability and the protocol a runtime implements for it.
CAPABILITY_PROTOCOLS: Final[dict[RuntimeCapability, type]] = {
    RuntimeCapability.INTERRUPT: Interruptible,
    RuntimeCapability.SWITCH: Switchable,
    RuntimeCapability.ASK: AsksPerson,
    RuntimeCapability.FORK: Forkable,
}

RuntimeFactory = Callable[[RuntimeConfig], Runtime]


@dataclass(frozen=True, slots=True)
class ProgramSearch:
    """How to find a runtime's program: commands tried in order, then extra folders."""

    # (program, extra args), e.g. ("hermes", ("acp",)).
    commands: tuple[tuple[str, tuple[str, ...]], ...]
    # Folders searched when the program is not on PATH.
    extra_dirs: tuple[Path, ...] = ()

    def find(self) -> tuple[str, ...] | None:
        """The argv that starts the runtime, or None when it is not installed here."""
        for program, args in self.commands:
            found = shutil.which(program)
            if found is None:
                name = f"{program}.exe" if sys.platform == "win32" else program
                found = next((str(d / name) for d in self.extra_dirs if (d / name).is_file()), None)
            if found is not None:
                return (found, *args)
        return None


@dataclass(frozen=True, slots=True)
class RuntimeSpec:
    """A runtime's manifest, declared as ``SPEC`` in ``runtimes/<name>/spec.py``."""

    # The name stored in ``managed_agents.runtime``; it must match the folder.
    name: str
    label: str
    # The program a person installs, as named in "not installed" messages.
    program_name: str
    program: ProgramSearch
    # Imports the runtime module only when a session starts.
    load: Callable[[], RuntimeFactory]
    order: int = 100
    capabilities: frozenset[RuntimeCapability] = field(default_factory=frozenset)
    # False when the provider runs commands or code without asking this server, so read-only
    # and edit limit only its file edits (Hermes Agent's code and terminal tools).
    asks_before_commands: bool = True

    def find_program(self) -> tuple[str, ...] | None:
        return self.program.find()

    @property
    def modes(self) -> tuple[str, ...]:
        """The permission modes its agents may have."""
        if RuntimeCapability.ASK in self.capabilities:
            return PERMISSION_MODES
        return tuple(m for m in PERMISSION_MODES if m != ASK_MODE)

    def can(self, capability: RuntimeCapability, runtime: object) -> bool:
        """Whether the spec declares ``capability`` and ``runtime`` implements it."""
        return capability in self.capabilities and isinstance(
            runtime, CAPABILITY_PROTOCOLS[capability]
        )

    def missing_text(self) -> str:
        return f"{self.label} ({self.program_name}) is not installed on this computer"

    def require_program(self, configured: tuple[str, ...] | None) -> tuple[str, ...]:
        """The argv to start: the configured one, else the installed program."""
        if configured is not None:
            return configured
        found = self.find_program()
        if found is None:
            raise TurnError("crashed", self.missing_text())
        return found


__all__ = [
    "ASK_MODE",
    "CAPABILITY_PROTOCOLS",
    "HELPER_TOOLS",
    "MCP_SERVER_NAME",
    "PERMISSION_MODES",
    "AsksPerson",
    "Forkable",
    "Interruptible",
    "ModelChoice",
    "ProgramSearch",
    "Progress",
    "ProgressKind",
    "ProgressSink",
    "Runtime",
    "RuntimeCapability",
    "RuntimeConfig",
    "RuntimeFactory",
    "RuntimeSpec",
    "StepOutcome",
    "Switchable",
    "ToolAnswer",
    "ToolAsk",
    "ToolAsker",
    "TurnError",
    "TurnErrorKind",
    "TurnResult",
    "ask_label",
    "limited_error",
    "step_label",
]
