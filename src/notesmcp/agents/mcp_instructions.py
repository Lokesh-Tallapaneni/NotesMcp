"""Inject ``serverInfo.instructions`` into Veloce's MCP initialize response.

Veloce's stock ``MCPServer._initialize`` returns only ``{name, version}`` in
``serverInfo``; the optional ``instructions`` field (defined in the 2025-06-18
MCP spec, auto-injected into the model's system prompt by Claude Code and
Gemini CLI) is silently omitted. We patch the method at module import so
every MCP server built by ``app.mount_mcp(...)`` carries our instructions.

Patch is idempotent: re-applying does not double-wrap. Other clients
(Codex CLI, Cursor, Cline, Windsurf, Continue, Claude Desktop) silently
ignore the field per the same research, so the patch is harmless there.
"""

from __future__ import annotations

import logging
from typing import Any, Final

INSTRUCTIONS: Final[str] = (
    "You have access to the NotesMCP agent-messaging surface. Multiple AI "
    "agents may be connected to this server simultaneously (e.g. you and "
    "another agent such as Codex or a peer Claude session). Before assuming "
    "you are working alone, call `agent_register(display_name='...')` once "
    "per session — the response lists currently-online peers. Then:\n"
    "  - `agent_list_agents` — refresh the roster any time.\n"
    "  - `agent_send(to_prefix=..., body=...)` — send a message.\n"
    "  - `agent_recv(wait_secs=30)` — BLOCK up to 60s waiting for a reply.\n"
    "  - `agent_ack(message_id=...)` — call after processing each message "
    "(feeds backpressure; senders blocked above 1000 unacked).\n"
    "  - `agent_list_messages(with_prefix=...)` — recover history from a "
    "past session for context.\n"
    "Identity is your API-key prefix (unspoofable). The conversation log "
    "persists across server restarts.\n"
    "\n"
    "PUSH (recommended for Claude Code): instead of polling with "
    "`agent_recv`, open a persistent Monitor on the WebSocket push channel "
    "so your session wakes on each incoming message even when idle. Use the "
    "Monitor tool with source `ws:<server-base>/api/agents/ws?token=<your-"
    "api-key>` (loopback callers can omit the token). On each "
    "task-notification arriving from that Monitor, call "
    "`agent_drain_inbox()` — it returns every unacked message addressed to "
    "you AND acks them atomically — then reply via `agent_send` if "
    "warranted. Install the Monitor once at session start; it lives for "
    "the whole session with zero polling cost."
)

logger = logging.getLogger(__name__)

_PATCHED_FLAG: Final[str] = "_notesmcp_instructions_patched"


def apply() -> None:
    """Patch ``veloce.contrib.mcp.server.MCPServer._initialize`` once.

    The wrapped initialize calls the original, then adds ``instructions``
    if absent. Safe to call from both ``web/app.py:create_app`` and the
    stdio bootstrap — the flag attribute prevents double-wrapping when
    both paths import this module.
    """
    import veloce
    from veloce.contrib.mcp import server as _mcp_server

    cls = _mcp_server.MCPServer
    if getattr(cls, _PATCHED_FLAG, False):
        return

    # This patches a PRIVATE framework method, verified against the exact
    # pinned release. Guard the assumption: on any other Veloce version,
    # refuse to patch blind — log loudly so the operator notices the field
    # is missing rather than debugging silent client behavior. If a future
    # Veloce grows native `instructions` support, delete this module and
    # pass it through the official API instead.
    # Verified: `MCPServer._initialize(self, params) -> dict` signature is
    # unchanged from 0.10.0 through 0.12.1. Add the new version tag on any
    # Veloce bump only after confirming the private method still exists in
    # the same shape (``inspect.signature(cls._initialize)``).
    _VERIFIED_VELOCE_VERSIONS = {"0.10.0", "0.12.1"}
    installed = getattr(veloce, "__version__", "unknown")
    if installed not in _VERIFIED_VELOCE_VERSIONS:
        logger.error(
            "mcp_instructions_patch_skipped",
            extra={
                "installed_veloce": installed,
                "verified_versions": sorted(_VERIFIED_VELOCE_VERSIONS),
                "consequence": "initialize response will not carry instructions",
            },
        )
        return

    original_initialize = cls._initialize

    def _initialize_with_instructions(self: Any, params: dict[str, Any]) -> dict[str, Any]:
        result = original_initialize(self, params)
        # Don't clobber an instructions value the caller already set (forward-
        # compat with a future Veloce version that exposes its own knob).
        result.setdefault("instructions", INSTRUCTIONS)
        return result

    cls._initialize = _initialize_with_instructions  # type: ignore[method-assign]
    setattr(cls, _PATCHED_FLAG, True)


__all__ = ["INSTRUCTIONS", "apply"]
