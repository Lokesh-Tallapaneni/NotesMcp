"""Which tool calls an agent makes without asking, by its permission mode.

Every runtime that hears a tool call before it runs (Claude Code's ``can_use_tool``, ACP's
``session/request_permission``) answers it here, so a mode means the same with every provider
and can change between two calls without a restart.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ToolKind = Literal["read", "edit", "other"]


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A tool call as the policy sees it: what it does and the paths it touches."""

    kind: ToolKind
    paths: tuple[str, ...] = ()
    # One of this server's own tools: always allowed, the agent talks through them.
    notesmcp: bool = False


def inside(path: str, folder: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(folder.resolve())
    except (OSError, ValueError):
        return False


def allowed(mode: str, call: ToolCall, workdir: Path) -> bool:
    """Whether ``call`` runs in ``mode``: reads (read-only) or reads and edits (edit) inside the
    agent's folder, anything (full)."""
    if mode == "full" or call.notesmcp:
        return True
    if not all(inside(p, workdir) for p in call.paths):
        return False
    if mode == "edit":
        return call.kind in ("read", "edit")
    return call.kind == "read"


__all__ = ["ToolCall", "ToolKind", "allowed", "inside"]
