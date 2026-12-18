"""Agents: the briefing, messaging, rules and connected keys."""

from __future__ import annotations

from typing import Any

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields
from notesmcp.web.schemas.items import ItemResponse
from notesmcp.web.schemas.sources import SourceCardResponse


class AgentContextCountsResponse(WireModel):
    overdue: int
    due_today: int
    inbox: int
    assigned_to_me: int
    stale: int
    sources_healthy: int
    sources_amber: int
    sources_red: int
    sources_grey: int
    sources_unconfigured: int = 0


class AgentContextResponse(WireModel):
    """One-shot LLM briefing across every triage bucket + source health."""

    generated_at: str
    overdue: list[ItemResponse]
    due_today: list[ItemResponse]
    planned_today: list[ItemResponse]
    snoozed_waking_today: list[ItemResponse]
    recently_done: list[ItemResponse]
    inbox: list[ItemResponse]
    assigned_to_me: list[ItemResponse]
    stale: list[ItemResponse]
    sources: list[SourceCardResponse]
    counts: AgentContextCountsResponse
    # Today's buckets only, by name: whether it was cut, its full size, the cursor resuming it.
    truncated: dict[str, bool]
    totals: dict[str, int]
    next_cursor: dict[str, str | None]
    partial: bool
    # What this key is limited to ({projects: [{project_id, path, access}], action_groups:
    # [{key, label, state}] | null, reach}); null when it reaches everything its scope allows.
    # A plain object: a typed one would push this tool past its tools/list size budget.
    limits: dict[str, Any] | None


class AgentWhoamiResponse(WireModel):
    prefix: str
    display_name: str | None
    registered: bool
    scope: str
    kind: str


class AgentBroadcastResponse(WireModel):
    sent_to: list[str]
    held: list[str]
    skipped: dict[str, str]


class AgentPeerResponse(WireModel):
    prefix: str
    display_name: str
    about: str | None = None


class AgentResponse(WireModel):
    prefix: str
    display_name: str
    registered_at: str
    last_seen_at: str
    about: str | None = None


class AgentMessageResponse(WireModel):
    id: str
    from_prefix: str
    to_prefix: str
    reply_to: str | None
    body: str
    created_at: str
    acked_at: str | None


class AgentSendResponse(AgentMessageResponse):
    """send_message: the row, the chat it landed in, and delivered, queued or waiting."""

    chat_id: str | None
    status: str


class AgentRegisterResponse(AgentResponse):
    """register_agent returns the caller's Agent plus peer summary + welcome."""

    peers: list[AgentPeerResponse]
    welcome: str


class AgentRecvResponse(WireModel):
    messages: list[AgentMessageResponse]
    next_cursor: str | None


class AgentAckResponse(WireModel):
    acked: list[str]


class AgentDrainResponse(WireModel):
    messages: list[AgentMessageResponse]
    truncated: bool
    # Pass as ``ack`` on the next drain to ack these messages; None when none were returned.
    lease: str | None


class AgentListResponse(PageFields):
    you: str
    items: list[AgentResponse]


class AgentMessagesHistoryResponse(PageFields):
    items: list[AgentMessageResponse]


class AgentRuleResponse(WireModel):
    rule: str
    label: str
    enabled: bool


class AgentRulesResponse(WireModel):
    rules: list[AgentRuleResponse]


class KeyLastChangeResponse(WireModel):
    """The most recent change a key made."""

    op: str
    at: str


class ConnectedKeyResponse(WireModel):
    changes_today: int
    changes_week: int
    label: str
    prefix: str
    scope: str
    kind: str
    last_used_at: str | None
    status: str
    expires_at: str | None
    last_change: KeyLastChangeResponse | None
    reach: str  # the key's projects and action groups in one line; empty: no limits


class ConnectedKeysResponse(PageFields):
    """Active API keys with their scope, last use and last change; the sums cover every key."""

    items: list[ConnectedKeyResponse]
    live_now: int
    toolset: str
    changes_week: int
    pending_review: int
