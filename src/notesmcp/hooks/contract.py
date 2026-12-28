"""What a hook or a scheduled job is and what it is given: declared by the files in ``hooks/``."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from notesmcp.core.sync_changes import SyncChanges
from notesmcp.providers.contract import SyncOutcome

EventName = Literal["sync.finished", "source.connected", "source.disconnected", "item.body_changed"]


@dataclass(frozen=True, slots=True)
class SyncFinished:
    """One sync run has ended; ``changes`` is what it wrote into the cache."""

    source: str
    outcome: SyncOutcome
    changes: SyncChanges
    finished_at: datetime

    @property
    def name(self) -> EventName:
        return "sync.finished"


@dataclass(frozen=True, slots=True)
class SourceChanged:
    """A source's credentials were saved (connected) or removed (disconnected)."""

    source: str
    connected: bool
    at: datetime

    @property
    def name(self) -> EventName:
        return "source.connected" if self.connected else "source.disconnected"


@dataclass(frozen=True, slots=True)
class BodyChanged:
    """A write through this server set an item's body; its hooks finish before the write returns."""

    item_id: str
    source: str
    op: str
    body: str
    at: datetime

    @property
    def name(self) -> EventName:
        return "item.body_changed"


HookEvent = SyncFinished | SourceChanged | BodyChanged


@dataclass(frozen=True, slots=True)
class HookContext:
    """What a hook may use, built by the aggregator: never the raw cache."""

    name: str
    logger: logging.LoggerAdapter[logging.Logger]
    # A live-update event for open pages and phones.
    publish: Callable[[dict[str, Any]], Awaitable[None]]
    # Item rows by id, read only; unknown ids are skipped.
    get_items: Callable[[list[str]], Awaitable[list[dict[str, Any]]]]
    # Record the ``[[wikilinks]]`` in an item's body.
    refresh_wikilinks: Callable[[str, str], Awaitable[None]]
    # A source's display name ("Todoist").
    source_title: Callable[[str], str]
    # Sync a source on a background tick that starts now, stale or not; False when no
    # background sync runs (tests, ``--doctor``) or the source is not configured.
    sync_soon: Callable[[str], bool]


HookRun = Callable[[SyncFinished, HookContext], Awaitable[None]]
SourceHookRun = Callable[[SourceChanged, HookContext], Awaitable[None]]
BodyHookRun = Callable[[BodyChanged, HookContext], Awaitable[None]]


def _finished_ok(event: SyncFinished) -> bool:
    return event.outcome == "ok"


def _always(event: Any) -> bool:
    return True


@dataclass(frozen=True, slots=True, kw_only=True)
class HookSpec:
    """A hook: what runs, on which event and sources, and whether it is on by default.

    ``run`` and ``when`` take the event named by ``event``; ``on_sync`` and ``on_source`` type
    them for the hook's author, and the runner only hands a hook its own kind of event.
    """

    name: str
    event: EventName
    run: Callable[[Any, HookContext], Awaitable[None]]
    sources: frozenset[str] | Literal["*"] = "*"
    when: Callable[[Any], bool] = _finished_ok
    timeout_secs: float = 10.0
    order: int = 100
    default_enabled: bool = False

    def matches(self, event: HookEvent) -> bool:
        """Whether this hook runs for ``event`` (its ``when`` aside)."""
        return event.name == self.event and (self.sources == "*" or event.source in self.sources)


def on_sync(
    *,
    name: str,
    sources: frozenset[str] | Literal["*"] = "*",
    when: Callable[[SyncFinished], bool] = _finished_ok,
    timeout_secs: float = 10.0,
    order: int = 100,
    default_enabled: bool = False,
) -> Callable[[HookRun], HookSpec]:
    """Declare a ``sync.finished`` hook; the decorated name becomes its ``HookSpec``."""

    def declare(run: HookRun) -> HookSpec:
        return HookSpec(
            name=name,
            event="sync.finished",
            run=run,
            sources=sources,
            when=when,
            timeout_secs=timeout_secs,
            order=order,
            default_enabled=default_enabled,
        )

    return declare


@dataclass(frozen=True, slots=True)
class Maintenance:
    """Housekeeping a job may run at ``now``; each keeps this server's retention settings."""

    # Archived items past their time in the archive; returns how many went.
    purge_archived: Callable[[datetime], Awaitable[int]]
    # Change-log entries older than 90 days (Review's and "created by" entries stay).
    prune_change_log: Callable[[datetime], Awaitable[None]]
    # Idempotency keys past their TTL; returns how many went.
    purge_idempotency_keys: Callable[[datetime], Awaitable[int]]
    # Rejected record writes past their retention, and beyond the cap per project.
    prune_record_failures: Callable[[datetime], Awaitable[None]]
    # Webhook deliveries a week after they were sent, and failed ones beyond 100 per webhook.
    prune_webhook_attempts: Callable[[datetime], Awaitable[None]]
    prune_automation_runs: Callable[[datetime], Awaitable[None]]
    prune_agent_runs: Callable[[datetime], Awaitable[None]]
    # Agent messages read or declined 90 days ago, and unread ones 30 days old nobody can read.
    prune_agent_messages: Callable[[datetime], Awaitable[int]]
    # OAuth codes, tokens and registrations past use; returns how many connections ended.
    purge_oauth: Callable[[datetime], Awaitable[int]]
    # The query planner's statistics, so plans keep using the right index as data grows.
    refresh_planner_stats: Callable[[], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class JobContext:
    """What a scheduled job may use, built by the aggregator: never the raw cache."""

    name: str
    logger: logging.LoggerAdapter[logging.Logger]
    now: datetime
    maintenance: Maintenance
    # Queue each webhook's new events and send the due ones; returns how many were delivered.
    deliver_webhooks: Callable[[datetime], Awaitable[int]]
    # The same for automations: queue what each matched, render and send the due runs.
    deliver_automations: Callable[[datetime], Awaitable[int]]
    # Check for an app update once a day; a headless server also installs it at its set hour.
    check_updates: Callable[[datetime], Awaitable[None]]


JobRun = Callable[[JobContext], Awaitable[None]]


@dataclass(frozen=True, slots=True, kw_only=True)
class JobSpec:
    """A job run from the background loop once ``every`` has passed since its last run."""

    name: str
    every: timedelta
    run: JobRun
    timeout_secs: float = 60.0
    default_enabled: bool = False


def every(
    *,
    name: str,
    minutes: int = 0,
    hours: int = 0,
    timeout_secs: float = 60.0,
    default_enabled: bool = False,
) -> Callable[[JobRun], JobSpec]:
    """Declare a scheduled job; the decorated name becomes its ``JobSpec``."""
    interval = timedelta(minutes=minutes, hours=hours)
    if interval <= timedelta(0):
        raise ValueError(f"job {name!r} needs a positive interval")

    def declare(run: JobRun) -> JobSpec:
        return JobSpec(
            name=name,
            every=interval,
            run=run,
            timeout_secs=timeout_secs,
            default_enabled=default_enabled,
        )

    return declare


def on_source(
    *,
    name: str,
    connected: bool,
    sources: frozenset[str] | Literal["*"] = "*",
    timeout_secs: float = 10.0,
    order: int = 100,
    default_enabled: bool = False,
) -> Callable[[SourceHookRun], HookSpec]:
    """Declare a hook on a source being connected (or, ``connected=False``, disconnected)."""

    def declare(run: SourceHookRun) -> HookSpec:
        return HookSpec(
            name=name,
            event="source.connected" if connected else "source.disconnected",
            run=run,
            sources=sources,
            when=_always,
            timeout_secs=timeout_secs,
            order=order,
            default_enabled=default_enabled,
        )

    return declare


def on_body_changed(
    *,
    name: str,
    sources: frozenset[str] | Literal["*"] = "*",
    timeout_secs: float = 10.0,
    order: int = 100,
    default_enabled: bool = False,
) -> Callable[[BodyHookRun], HookSpec]:
    """Declare a hook run inside a write that set an item's body, before the write returns.

    It delays the write by its own run, so it must be quick; a failure or a timeout is logged
    and never fails the write, which is already stored.
    """

    def declare(run: BodyHookRun) -> HookSpec:
        return HookSpec(
            name=name,
            event="item.body_changed",
            run=run,
            sources=sources,
            when=_always,
            timeout_secs=timeout_secs,
            order=order,
            default_enabled=default_enabled,
        )

    return declare


__all__ = [
    "BodyChanged",
    "BodyHookRun",
    "EventName",
    "HookContext",
    "HookEvent",
    "HookRun",
    "HookSpec",
    "JobContext",
    "JobRun",
    "JobSpec",
    "Maintenance",
    "SourceChanged",
    "SourceHookRun",
    "SyncFinished",
    "every",
    "on_body_changed",
    "on_source",
    "on_sync",
]
