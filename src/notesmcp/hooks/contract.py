"""What a sync hook is and what it is given: one ``HookSpec`` per hook file in ``hooks/``."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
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


__all__ = ["HookContext", "HookRun", "HookSpec", "SyncFinished", "on_sync"]
