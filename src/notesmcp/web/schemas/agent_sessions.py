"""Managed agent sessions on the Agents page and the phone."""

from __future__ import annotations

from pydantic import Field

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class AgentPausedThreadResponse(WireModel):
    # Pass this to POST /agents/pairs/resume.
    pair: str
    peer: str
    peer_name: str


class AgentModelResponse(WireModel):
    # What to send as ``model``; the provider's own id or alias.
    id: str
    name: str
    description: str


class AgentSessionResponse(WireModel):
    id: str
    name: str
    # A registered runtime name (claude, codex, hermes, opencode, ...), and how to show it.
    runtime: str
    runtime_label: str
    workdir: str
    # read-only, edit, ask or full.
    permission_mode: str
    model: str | None
    # What the person said it does ("Writes and runs tests"); sent with every turn.
    role: str | None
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
    # When it entered its state: a slow start counts from here.
    state_since: str | None = None
    # When a usage limit lets it answer again (state limited); null when the reset is not known.
    resume_at: str | None = None
    # The provider's models while the agent runs; empty when it lists none or is stopped.
    models: list[AgentModelResponse] = Field(default_factory=list)
    # Whether a mode or model change applies without a restart (the session goes on).
    switches_live: bool = False
    # False when its provider runs commands and code without asking (Hermes Agent): read-only
    # and edit then limit only its file edits.
    asks_before_commands: bool = True
    # The permission modes it may have; "ask" only where the runtime can ask you.
    modes: list[str] = Field(default_factory=list)


class AgentRuntimeResponse(WireModel):
    runtime: str
    label: str
    # Whether its program is installed on the server's computer, and if not, the sentence why.
    available: bool
    reason: str | None
    # The permission modes its agents may have.
    modes: list[str] = Field(default_factory=list)
    # Whether it asks before running a command (False: it runs them unasked in every mode).
    asks_before_commands: bool


class AgentRuntimesResponse(PageFields):
    items: list[AgentRuntimeResponse]


class AgentFolderResponse(WireModel):
    name: str
    path: str


class AgentFoldersResponse(WireModel):
    # The open folder, and the one above it (null at the top of a drive).
    path: str
    parent: str | None
    folders: list[AgentFolderResponse]
    # How many folders it holds; an answer lists the first 500.
    total: int
    # Where browsing can start: the home folder and each drive.
    places: list[AgentFolderResponse]
    # Why an agent may not work in the open folder; null when it may.
    refusal: str | None


class AgentSessionsResponse(PageFields):
    items: list[AgentSessionResponse]
    runtimes: list[AgentRuntimeResponse]
    # Whether this server runs agents (only `notesmcp --web` does).
    running: bool
    # Whether the caller may create, delete or change agents (only on the server's computer).
    can_manage: bool
    # Replies in a row between two agents before their thread pauses.
    pair_limit: int
    # A working-folder hint in the server's own path style (the form's placeholder).
    workdir_example: str
    # Whether the caller may give an agent full access and browse folders: on the server's
    # computer, or signed in to the web pages from any device.
    full_here: bool
    # The folders agents already work in, most recently changed first (New agent offers them).
    workdirs: list[str]
