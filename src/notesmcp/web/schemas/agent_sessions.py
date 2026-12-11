"""Managed agent sessions on the Agents page and the phone."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class AgentPausedThreadResponse(WireModel):
    # Pass this to POST /agent-sessions/pairs/resume.
    pair: str
    peer: str
    peer_name: str


class AgentSessionResponse(WireModel):
    id: str
    name: str
    # claude, codex or hermes, and how to show it.
    runtime: str
    runtime_label: str
    workdir: str
    # read-only, edit or full.
    permission_mode: str
    model: str | None
    # Seconds; null means the server default (120 s without output, 15 minutes a turn).
    idle_s: int | None
    cap_s: int | None
    # The agent's own key, which other agents send messages to.
    key_prefix: str
    # Whether it starts with the server.
    enabled: bool
    # stopped, starting, idle, working or failed, and the words to show for it.
    state: str
    state_text: str
    last_error: str | None
    # Threads with another agent paused after too many replies in a row.
    paused: list[AgentPausedThreadResponse]
    # Opens the session in a terminal (Codex only); only a caller on this computer gets it.
    attach_command: str | None
    created_at: str
    # When the message it is answering arrived at the agent; null unless working.
    working_since: str | None


class AgentRuntimeResponse(WireModel):
    runtime: str
    label: str
    # Whether its program is installed on the server's computer, and if not, the sentence why.
    available: bool
    reason: str | None


class AgentSessionsResponse(PageFields):
    items: list[AgentSessionResponse]
    runtimes: list[AgentRuntimeResponse]
    # Whether this server runs agents (only `notesmcp --web` does).
    running: bool
    # Whether the caller may create, delete or change agents (only on the server's computer).
    can_manage: bool
    # Replies in a row between two agents before their thread pauses.
    pair_limit: int


class AgentTurnResponse(WireModel):
    id: str
    message_id: str
    peer: str
    peer_name: str
    attempt: int
    # working, done, timed_out or failed.
    outcome: str
    reply_message_id: str | None
    error: str | None
    started_at: str
    ended_at: str | None
    # The message and the reply, shortened to 2000 characters; null when gone or not yet sent.
    incoming: str | None
    reply: str | None


class AgentTurnsResponse(PageFields):
    items: list[AgentTurnResponse]
