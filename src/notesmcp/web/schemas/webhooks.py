"""Outbound webhooks on the Settings page."""

from __future__ import annotations

from typing import Any

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class WebhookResponse(WireModel):
    id: str
    url: str
    # The receiver's host, which the list shows instead of the full address.
    host: str
    events: list[str]
    project_id: str | None
    enabled: bool
    # Why it was turned off after failures in a row (the last error), or null.
    disabled_reason: str | None
    consecutive_failures: int
    last_delivered_at: str | None
    created_at: str
    # Change-log rows a turned-off webhook holds back from pruning, when that is many.
    held_changes: int | None
    # Groups of rules an event must meet, as automations have ({}: every event is sent).
    conditions: dict[str, Any]


class WebhooksResponse(PageFields):
    items: list[WebhookResponse]
    # Every event a webhook can ask for, in the order the page lists them.
    events: list[str]
    # Whether a LAN or loopback receiver is allowed (NOTESMCP_WEBHOOKS_ALLOW_PRIVATE).
    allow_private: bool


class WebhookSecretResponse(WireModel):
    webhook: WebhookResponse
    # Shown once: every delivery's X-NotesMCP-Signature is its HMAC-SHA256 of the body.
    secret: str


class WebhookTestResponse(WireModel):
    ok: bool
    # The receiver's HTTP status, or null when it could not be reached.
    status_code: int | None
    # Why it failed, in a sentence; null when it was delivered.
    failure: str | None
    response_excerpt: str
    duration_ms: int


class WebhookAttemptResponse(WireModel):
    id: int
    delivery_id: str
    event: str
    # pending (waiting for a retry), sent or failed (gave up).
    status: str
    attempts: int
    status_code: int | None
    response_excerpt: str | None
    duration_ms: int | None
    at: str | None
    next_at: str


class WebhookAttemptsResponse(PageFields):
    items: list[WebhookAttemptResponse]
