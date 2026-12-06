"""What a hook or a scheduled job is and what it is given: declared by the files in ``hooks/``."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from notesmcp.core.sync_changes import SyncChanges
from notesmcp.providers.contract import SyncOutcome


@dataclass(frozen=True, slots=True)
class SyncFinished:
    """One sync run has ended; ``changes`` is what it wrote into the cache."""

    source: str
    outcome: SyncOutcome
    changes: SyncChanges
    finished_at: datetime


@dataclass(frozen=True, slots=True)
class HookContext:
    """What a hook may use, built by the aggregator: never the raw cache."""

    name: str
    logger: logging.LoggerAdapter[logging.Logger]
    # A live-update event for open pages and phones.
    publish: Callable[[dict[str, Any]], Awaitable[None]]
    # Item rows by id, read only; unknown ids are skipped.
    get_items: Callable[[list[str]], Awaitable[list[dict[str, Any]]]]
    # Log an upstream change: item id, source name, diff ``{field: [before, after]}``.
    record_upstream_change: Callable[[str, str, dict[str, list[Any]]], Awaitable[None]]
    # Record the ``[[wikilinks]]`` in an item's body.
    refresh_wikilinks: Callable[[str, str], Awaitable[None]]
    # A source's display name ("Todoist").
    source_title: Callable[[str], str]


HookRun = Callable[[SyncFinished, HookContext], Awaitable[None]]


def _finished_ok(event: SyncFinished) -> bool:
    return event.outcome == "ok"


@dataclass(frozen=True, slots=True, kw_only=True)
class HookSpec:
    """A hook: what runs, on which event and sources, and whether it is on by default."""

    name: str
    event: Literal["sync.finished"]
    run: HookRun
    sources: frozenset[str] | Literal["*"] = "*"
    when: Callable[[SyncFinished], bool] = _finished_ok
    timeout_secs: float = 10.0
    order: int = 100
    default_enabled: bool = False

    def matches(self, event: SyncFinished) -> bool:
        """Whether this hook runs for ``event`` (its ``when`` aside)."""
        return self.sources == "*" or event.source in self.sources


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


@dataclass(frozen=True, slots=True)
class JobContext:
    """What a scheduled job may use, built by the aggregator: never the raw cache."""

    name: str
    logger: logging.LoggerAdapter[logging.Logger]
    now: datetime
    maintenance: Maintenance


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


__all__ = [
    "HookContext",
    "HookRun",
    "HookSpec",
    "JobContext",
    "JobRun",
    "JobSpec",
    "Maintenance",
    "SyncFinished",
    "every",
    "on_sync",
]
