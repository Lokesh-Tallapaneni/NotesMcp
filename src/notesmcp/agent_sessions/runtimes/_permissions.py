"""Which tool calls an agent makes without asking, by its permission mode.

Every runtime that hears a tool call before it runs (Claude Code's ``can_use_tool``, ACP's
``session/request_permission``) answers it here, so a mode means the same with every provider
and can change between two calls without a restart.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final, Literal

from notesmcp.agent_sessions.runtime import ToolAnswer, ToolAsk, ToolAsker

ToolKind = Literal["read", "edit", "other"]


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A tool call as the policy sees it: what it does and the paths it touches."""

    kind: ToolKind
    # A read or edit naming no path is judged outside the folder; "." is the folder itself.
    paths: tuple[str, ...] = ()
    # One of this server's own tools: always allowed, the agent talks through them.
    notesmcp: bool = False


def inside(path: str, folder: Path) -> bool:
    """``path`` is in ``folder``; a relative path is read from ``folder``, the agent's own."""
    try:
        return (folder / path).resolve().is_relative_to(folder.resolve())
    except (OSError, ValueError):
        return False


Decision = Literal["allow", "deny", "ask"]

# What the agent tools and git read as configuration: an edit there can give the agent commands
# its mode refuses (an allow rule, a hook, an MCP server, a git hook) on its next start.
_TOOL_CONFIG: Final = frozenset(
    {".claude", ".codex", ".hermes", ".opencode", "opencode.json", "opencode.jsonc", ".git",
     ".mcp.json"}
)  # fmt: skip


def is_tool_config(path: str, folder: Path) -> bool:
    """``path`` is inside ``folder``'s own agent-tool or git configuration."""
    try:
        relative = (folder / path).resolve().relative_to(folder.resolve())
    except (OSError, ValueError):
        return False
    if not relative.parts:
        return False
    # Windows opens ".git", ".git." and ".git::$DATA" as one name.
    return relative.parts[0].lower().partition(":")[0].rstrip(". ") in _TOOL_CONFIG


def decide(mode: str, call: ToolCall, workdir: Path) -> Decision:
    """What ``mode`` says to ``call``: reads (read-only) or reads and edits (edit) inside the
    agent's folder run, anything runs (full), and in ask mode what is not a read inside the
    folder goes to the person."""
    if mode == "full" or call.notesmcp:
        return "allow"
    if call.kind == "edit" and any(is_tool_config(p, workdir) for p in call.paths):
        call = replace(call, kind="other")
    # Fails closed: a call whose paths the runtime could not tell is not inside the folder.
    within = bool(call.paths) and all(inside(p, workdir) for p in call.paths)
    if mode == "ask":
        return "allow" if call.kind == "read" and within else "ask"
    if not within:
        return "deny"
    if mode == "edit":
        return "allow" if call.kind in ("read", "edit") else "deny"
    return "allow" if call.kind == "read" else "deny"


def answer(decision: Decision, asker: ToolAsker | None, ask: ToolAsk) -> ToolAnswer:
    """The answer to a tool call: the mode's, or the person's when the mode leaves it to them."""
    if decision == "ask" and asker is not None:
        if len(ask.detail) > MAX_ASK_CHARS:
            return ToolAnswer(allow=False, reason=_TOO_LONG)
        return asker(ask)
    if decision == "allow":
        return ToolAnswer(allow=True)
    return ToolAnswer(allow=False, reason=_NOT_ALLOWED)


# What a person can still read before allowing it. A longer call is refused rather than shown cut,
# since allowing it would run the part they did not see.
MAX_ASK_CHARS: Final = 8000
_TOO_LONG = (
    f"This is too long to show the person in full (over {MAX_ASK_CHARS} characters), so it was "
    "not asked. Do it in smaller parts."
)
_NOT_ALLOWED = "This agent's permissions do not allow this tool. Do without it."


__all__ = [
    "MAX_ASK_CHARS",
    "Decision",
    "ToolCall",
    "ToolKind",
    "answer",
    "decide",
    "inside",
    "is_tool_config",
]
