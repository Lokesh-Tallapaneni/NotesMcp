"""Automations, their channels, runs, preview and backtest, as the API answers them."""

from __future__ import annotations

from typing import Any

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class AutomationFieldResponse(WireModel):
    path: str
    description: str
    example: str


class AutomationTriggerResponse(WireModel):
    name: str
    group: str
    label: str
    description: str
    # The values a message template can use for this trigger, as {{ path }}.
    fields: list[AutomationFieldResponse]


class AutomationChannelNameResponse(WireModel):
    id: str
    name: str
    preset: str


class AutomationPresetResponse(WireModel):
    name: str
    label: str
    method: str
    url: str
    content_type: str
    body: str
    secrets: list[str]
    headers: dict[str, str]
    hint: str


class AutomationCatalogResponse(WireModel):
    triggers: list[AutomationTriggerResponse]
    # The parts of `conditions`, each with what it holds.
    conditions: dict[str, str]
    # What a rule can check: {path, group, label, kind, ops, options}.
    fields: list[dict[str, Any]]
    # The operators each kind of record field takes.
    operators: dict[str, list[str]]
    # {id, name, project_id, project, fields: [{name, kind, options…}]}.
    record_types: list[dict[str, Any]]
    # The channels a message can go to (a person sets them up; an agent picks one by id).
    channels: list[AutomationChannelNameResponse]
    presets: list[AutomationPresetResponse]
    # Jinja filters beyond the standard ones, with what each does.
    filters: dict[str, str]


class AutomationResponse(WireModel):
    id: str
    name: str
    enabled: bool
    events: list[str]
    conditions: dict[str, Any]
    message: str
    channel_id: str
    channel_name: str
    per_minute: int
    # "you", or "agent:<name>" for a draft an agent wrote.
    created_by: str
    updated_by: str
    updated_at: str
    # Why it went off on its own (a condition that cannot be checked); None otherwise.
    disabled_reason: str | None


class AutomationsResponse(PageFields):
    items: list[AutomationResponse]


class AutomationRequestResponse(WireModel):
    """A rendered request with each secret shown as {{ secrets.name }}, never its value."""

    method: str
    url: str
    headers: dict[str, str]
    content_type: str
    body: str


class AutomationRenderedResponse(WireModel):
    event: str
    at: str
    item_id: str | None
    message: str
    request: AutomationRequestResponse | None
    # Why this event could not be rendered (field: reason); null when it rendered.
    error: str | None
    record_id: str | None


class AutomationTryResponse(WireModel):
    mode: str
    # Preview: whether it rendered a real event of the last week (false: a sample).
    real_event: bool | None = None
    preview: AutomationRenderedResponse | None = None
    # Backtest: how often it would have fired, and the newest messages it would have sent.
    days: int | None = None
    changes_read: int | None = None
    capped: bool | None = None
    matched: int | None = None
    per_day: dict[str, int] | None = None
    samples: list[AutomationRenderedResponse] | None = None
    # Items are shown as they are now, not as they were then.
    note: str | None = None


class AutomationChannelResponse(WireModel):
    id: str
    name: str
    preset: str
    method: str
    url: str
    headers: dict[str, str]
    content_type: str
    body: str
    sign: bool
    # Names of the secrets it keeps; their values are never returned.
    secrets: list[str]
    enabled: bool
    disabled_reason: str | None
    consecutive_failures: int
    last_delivered_at: str | None
    # Send it back with an edit: a channel changed since answers 409.
    generation: int
    # How many automations send through it.
    automations: int


class AutomationChannelsResponse(PageFields):
    items: list[AutomationChannelResponse]
    presets: list[AutomationPresetResponse]
    allow_private: bool


class AutomationChannelSavedResponse(WireModel):
    channel: AutomationChannelResponse
    # Shown once, when signing is first turned on: X-NotesMCP-Signature is its HMAC-SHA256.
    signing_secret: str | None


class AutomationChannelTestResponse(WireModel):
    ok: bool
    status_code: int | None
    failure: str | None
    response_excerpt: str
    duration_ms: int


class AutomationRunResponse(WireModel):
    id: int
    delivery_id: str
    event: str
    item_id: str | None
    # pending (waiting for a retry), sent or failed (gave up).
    status: str
    attempts: int
    status_code: int | None
    failure: str | None
    response_excerpt: str | None
    duration_ms: int | None
    queued_at: str
    at: str | None


class AutomationRunsResponse(PageFields):
    items: list[AutomationRunResponse]


class AutomationDescribeResponse(WireModel):
    # The conversation the request went to; the agent drafts there with the automation tools.
    chat_id: str
    agent_name: str
