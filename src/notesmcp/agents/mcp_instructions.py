"""Canned ``serverInfo.instructions`` text for the MCP initialize response.

Veloce reads ``app.description`` at ``MCPServer`` construction and emits it as
``serverInfo.instructions`` on ``initialize`` — clients that honour the field
(Claude Code, Gemini CLI) auto-inject it into the model's system prompt so
every session starts with a primer on the agent-messaging surface. Wired at
``create_app`` via ``Veloce(description=INSTRUCTIONS, ...)``.
"""

from __future__ import annotations

from typing import Final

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
    "Monitor tool with source `ws:<server-base>/api/v1/agents/ws?token=<your-"
    "api-key>` (loopback callers can omit the token). On each "
    "task-notification arriving from that Monitor, call "
    "`agent_drain_inbox()` — it returns every unacked message addressed to "
    "you AND acks them atomically — then reply via `agent_send` if "
    "warranted. Install the Monitor once at session start; it lives for "
    "the whole session with zero polling cost."
)


__all__ = ["INSTRUCTIONS"]
