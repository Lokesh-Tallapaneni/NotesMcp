"""Canned ``serverInfo.instructions`` text for the MCP initialize response.

Veloce reads ``app.description`` at ``MCPServer`` construction and emits it as
``serverInfo.instructions`` on ``initialize`` — clients that honour the field
(Claude Code, Gemini CLI) auto-inject it into the model's system prompt so
every session starts with a primer on agent messaging and on the rules every item tool
shares (paging, dates, idempotency, conflicts), written once here instead of in each tool
description. Wired at ``create_app`` via ``Veloce(description=INSTRUCTIONS, ...)``.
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
    "`agent_drain_inbox()` — it returns your unacked messages up to its limit "
    "and acks only those, so call it again while it reports more waiting — "
    "then reply via `agent_send` if "
    "warranted. Install the Monitor once at session start; it lives for "
    "the whole session with zero polling cost.\n"
    "\n"
    "Notes and tasks: start with `agent_context` for 'what is on my plate', use "
    "`find_items` for any list or search, and fetch several known items with "
    "find_items(ids=[...]) instead of `get_item` in a loop. Rules every tool follows:\n"
    "  - Lists page: while truncated=true, call again with the same filters and the "
    "returned cursor or next_offset.\n"
    "  - Dates take ISO 8601 or words ('next friday', 'tomorrow 9am'); days are decided in "
    "the server's time zone.\n"
    "  - Writes: pass idempotency_key where offered so a retry does not create twice, and "
    "expected_updated_at (the updated_at you read) to get a 409 instead of overwriting "
    "someone else's change.\n"
    "  - compact=true returns short body previews; read the full item when you need it.\n"
    "  - An agent key's changes wait for the owner's review; a write refused by a rule or "
    "scope says why in its error code."
)


__all__ = ["INSTRUCTIONS"]
