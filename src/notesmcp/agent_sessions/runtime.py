"""The contract every agent runtime (Claude Code, Codex, ACP agents) implements.

A runtime owns one long-lived session. ``run_turn`` blocks until the agent finishes the turn or
the supervisor's limits end it; the supervisor calls it through ``asyncio.to_thread``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal, Protocol

PERMISSION_MODES: Final[tuple[str, ...]] = ("read-only", "edit", "full")
# The name the runtimes give this server among their MCP servers.
MCP_SERVER_NAME: Final[str] = "notesmcp"

TurnErrorKind = Literal["idle", "cap", "crashed", "refused"]
ProgressKind = Literal["text", "thinking", "step"]
StepOutcome = Literal["running", "done", "failed"]

_COMMAND_CHARS: Final = 60
_PATH_KEYS: Final = ("file_path", "notebook_path", "path")
_EDIT_TOOLS: Final = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
_SEARCH_TOOLS: Final = frozenset({"Grep", "Glob"})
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
    # argv prefix that starts the runtime; None means the installed program.
    program: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class TurnResult:
    text: str
    session_ref: str | None
    # Prefixes the agent messaged itself during the turn, through this server's send_message.
    sent_to: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Progress:
    """One piece of a running turn: answer text, thinking, or a step starting or ending."""

    kind: ProgressKind
    text: str = ""
    step_id: str = ""
    label: str = ""
    outcome: StepOutcome = "running"


# Called on the runtime's own thread while ``run_turn`` blocks.
ProgressSink = Callable[[Progress], None]


def step_label(tool: str, args: Mapping[str, Any]) -> str:
    """A short label for a tool call from its name and main argument, never its input or output.

    ``tool`` uses Claude Code's names (Read, Edit, Bash, Grep, ``mcp__notesmcp__<tool>``); the
    other runtimes map their own kinds onto them.
    """
    if tool.startswith(_MCP_PREFIX):
        return f"NotesMCP: {tool[len(_MCP_PREFIX) :]}"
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


class TurnError(Exception):
    """A turn that did not finish: silent too long, over the cap, crashed or refused."""

    def __init__(self, kind: TurnErrorKind, message: str) -> None:
        self.kind: TurnErrorKind = kind
        self.message = message
        super().__init__(f"{kind}: {message}")


class Runtime(Protocol):
    @property
    def session_ref(self) -> str | None: ...

    @property
    def alive(self) -> bool: ...

    def start(self) -> None:
        """Start (or resume) the session; raises ``TurnError('crashed')`` if it cannot."""

    def run_turn(
        self, text: str, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None = None
    ) -> TurnResult:
        """Send one message and wait for the turn to end, reporting progress as it comes."""

    def stop(self) -> None:
        """End the session and kill its process tree."""


__all__ = [
    "MCP_SERVER_NAME",
    "PERMISSION_MODES",
    "Progress",
    "ProgressKind",
    "ProgressSink",
    "Runtime",
    "RuntimeConfig",
    "StepOutcome",
    "TurnError",
    "TurnErrorKind",
    "TurnResult",
    "step_label",
]
