"""The rows of ``cache.automations``: channels, automations and runs as the store reads them."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from notesmcp.cache._record_events import DELETED_OF_TYPE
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
class AgentAction:
    """Which agent an automation asks, how a run starts and in which conversation."""

    agent_id: str
    agent_name: str
    # "ask" (the person presses Run or Skip) or "auto".
    start: str
    # "new" conversation for each run, or "one" that goes on.
    chat: str
    per_hour: int


@dataclass(frozen=True, slots=True)
class StoredAutomation:
    id: str
    name: str
    enabled: bool
    events: tuple[str, ...]
    conditions: dict[str, Any]
    # The message to send, or the prompt when ``agent`` is asked.
    message: str
    channel_id: str | None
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
    # Set when it asks an agent instead of sending through a channel.
    agent: AgentAction | None = None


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


@dataclass(frozen=True, slots=True)
class NewAgentRun:
    """A run for an agent: ``prompt`` is the person's, ``about`` what the item or record says."""

    id: str
    automation_id: str
    agent_id: str
    agent_name: str
    agent_prefix: str
    event: str
    item_id: str | None
    record_id: str | None
    title: str
    prompt: str
    about: str
    status: str
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class StoredAgentRun:
    id: str
    automation_id: str
    agent_id: str
    agent_name: str
    agent_prefix: str
    event: str
    item_id: str | None
    record_id: str | None
    title: str
    prompt: str
    about: str
    status: str
    # What a queued run waits for, or why a run was skipped or failed.
    reason: str | None
    by_person: bool
    chat_id: str | None
    message_id: str | None
    queued_at: str
    started_at: str | None
    ended_at: str | None

    @property
    def deleted_record_type(self) -> str | None:
        """The type of the record this was about, once that record is deleted."""
        found = self.record_id or ""
        if not found.startswith(DELETED_OF_TYPE):
            return None
        return found.removeprefix(DELETED_OF_TYPE)

    @property
    def about_id(self) -> str | None:
        """The item or record this is about; None once a record is deleted."""
        return self.item_id or (None if self.deleted_record_type else self.record_id)


@dataclass(frozen=True, slots=True)
class RunWindow:
    """When one agent worked on a run: its changes then are the run's."""

    prefix: str
    label: str | None
    started_at: str
    ended_at: str | None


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
        channel_id=row["channel_id"],
        per_minute=int(row["per_minute"]),
        cursor=int(row["cursor"]),
        created_by=str(row["created_by"]),
        updated_by=str(row["updated_by"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        disabled_reason=row["disabled_reason"],
        ever_enabled=bool(row["ever_enabled"]),
        record_cursor=int(row["record_cursor"]),
        agent=_agent_action(row),
    )


def _agent_action(row: Any) -> AgentAction | None:
    if row["agent_id"] is None:
        return None
    return AgentAction(
        agent_id=str(row["agent_id"]),
        agent_name=str(row["agent_name"]),
        start=str(row["start_mode"]),
        chat=str(row["chat_mode"]),
        per_hour=int(row["per_hour"]),
    )


def run_row(row: Any) -> StoredRun:
    return StoredRun(**{name: row[name] for name in StoredRun.__slots__})


def agent_run_row(row: Any) -> StoredAgentRun:
    values = {name: row[name] for name in StoredAgentRun.__slots__}
    return StoredAgentRun(**{**values, "by_person": bool(values["by_person"])})


__all__ = [
    "AgentAction",
    "NewAgentRun",
    "NewRun",
    "RunWindow",
    "StoredAgentRun",
    "StoredAutomation",
    "StoredChannel",
    "StoredRun",
    "agent_run_row",
    "automation_row",
    "channel_row",
    "run_row",
]
