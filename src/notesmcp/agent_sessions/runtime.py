"""The contract every agent runtime (Claude Code, Codex, ACP agents) implements.

A runtime owns one long-lived session. ``run_turn`` blocks until the agent finishes the turn or
the supervisor's limits end it; the supervisor calls it through ``asyncio.to_thread``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Protocol

PERMISSION_MODES: Final[tuple[str, ...]] = ("read-only", "edit", "full")
# The name the runtimes give this server among their MCP servers.
MCP_SERVER_NAME: Final[str] = "notesmcp"

TurnErrorKind = Literal["idle", "cap", "crashed", "refused"]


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

    def run_turn(self, text: str, *, idle_s: float, cap_s: float) -> TurnResult:
        """Send one message and wait for the turn to end."""

    def stop(self) -> None:
        """End the session and kill its process tree."""


__all__ = [
    "MCP_SERVER_NAME",
    "PERMISSION_MODES",
    "Runtime",
    "RuntimeConfig",
    "TurnError",
    "TurnErrorKind",
    "TurnResult",
]
