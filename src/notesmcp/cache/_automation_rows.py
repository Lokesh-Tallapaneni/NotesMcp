"""The rows of ``cache.automations``: channels, automations and runs as the store reads them."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from notesmcp.core.conditions import from_flat


@dataclass(frozen=True, slots=True)
class StoredChannel:
    id: str
    name: str
    preset: str
    method: str
    url: str
    headers: dict[str, str]
    content_type: str
    body: str
    sign: bool
    secret_names: tuple[str, ...]
    enabled: bool
    disabled_reason: str | None
    consecutive_failures: int
    last_delivered_at: str | None
    created_at: str
    updated_at: str
    generation: int = 0


@dataclass(frozen=True, slots=True)
class StoredAutomation:
    id: str
    name: str
    enabled: bool
    events: tuple[str, ...]
    conditions: dict[str, Any]
    message: str
    channel_id: str
    per_minute: int
    cursor: int
    created_by: str
    updated_by: str
    created_at: str
    updated_at: str
    disabled_reason: str | None = None
    ever_enabled: bool = False
    # Its cursor in the record event log, beside ``cursor`` in the change log.
    record_cursor: int = 0


@dataclass(frozen=True, slots=True)
class StoredRun:
    id: int
    automation_id: str
    channel_id: str
    delivery_id: str
    event: str
    item_id: str | None
    request: str
    attempt: int
    next_at: str
    status: str
    response_code: int | None
    response_excerpt: str | None
    failure: str | None
    duration_ms: int | None
    queued_at: str
    at: str | None


@dataclass(frozen=True, slots=True)
class NewRun:
    """A run to queue: its event, the item it is about and the rendered request (as JSON)."""

    delivery_id: str
    event: str
    item_id: str | None
    request: str
    # When it may first be sent (default: now); a fold waits for the end of its minute.
    next_at: datetime | None = None
    record_id: str | None = None


def channel_row(row: Any) -> StoredChannel:
    return StoredChannel(
        id=str(row["id"]),
        name=str(row["name"]),
        preset=str(row["preset"]),
        method=str(row["method"]),
        url=str(row["url"]),
        headers=dict(json.loads(row["headers"])),
        content_type=str(row["content_type"]),
        body=str(row["body"]),
        sign=bool(row["sign"]),
        secret_names=tuple(json.loads(row["secret_names"])),
        enabled=bool(row["enabled"]),
        disabled_reason=row["disabled_reason"],
        consecutive_failures=int(row["consecutive_failures"]),
        last_delivered_at=row["last_delivered_at"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        generation=int(row["generation"]),
    )


def automation_row(row: Any) -> StoredAutomation:
    events = tuple(json.loads(row["events"]))
    return StoredAutomation(
        id=str(row["id"]),
        name=str(row["name"]),
        enabled=bool(row["enabled"]),
        events=events,
        # One saved before joined conditions reads as the groups of rules it means.
        conditions=from_flat(json.loads(row["conditions"]), events),
        message=str(row["message"]),
        channel_id=str(row["channel_id"]),
        per_minute=int(row["per_minute"]),
        cursor=int(row["cursor"]),
        created_by=str(row["created_by"]),
        updated_by=str(row["updated_by"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        disabled_reason=row["disabled_reason"],
        ever_enabled=bool(row["ever_enabled"]),
        record_cursor=int(row["record_cursor"]),
    )


def run_row(row: Any) -> StoredRun:
    return StoredRun(**{name: row[name] for name in StoredRun.__slots__})


__all__ = [
    "NewRun",
    "StoredAutomation",
    "StoredChannel",
    "StoredRun",
    "automation_row",
    "channel_row",
    "run_row",
]
