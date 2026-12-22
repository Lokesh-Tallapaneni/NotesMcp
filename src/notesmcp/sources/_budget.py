"""Per-run limits and checkpoints shared by the remote sources."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Protocol

from notesmcp.core.errors import AdapterError
from notesmcp.providers.timestamps import parse_iso

if TYPE_CHECKING:
    from notesmcp.providers.context import ProviderStore


class _BudgetSettings(Protocol):
    @property
    def sync_max_items_per_run(self) -> int: ...
    @property
    def sync_deadline_secs(self) -> float: ...


__all__ = ["Checkpoint", "SyncBudget", "checkpoint_instant", "is_after"]


def checkpoint_instant(value: str) -> datetime:
    """The instant an upstream timestamp names; text order is wrong for mixed precision or zones."""
    try:
        parsed = parse_iso(value)
    except ValueError:
        parsed = None
    if parsed is None:
        raise AdapterError(backend="sync", message=f"not a timestamp: {value!r}")
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def is_after(value: str, start: str | None) -> bool:
    """Whether ``value`` is a later instant than ``start`` (always, without a start).

    A run that resumes from an inclusive ``start`` stops at its budget only once this holds, so
    the next run never begins where this one did: many rows sharing one timestamp cannot stall it.
    """
    return start is None or checkpoint_instant(value) > checkpoint_instant(start)


@dataclass(slots=True)
class SyncBudget:
    """How many items and how much time one sync run may use."""

    max_items: int
    deadline: float
    items: int = 0

    @classmethod
    def from_settings(cls, settings: _BudgetSettings) -> SyncBudget:
        return cls(
            max_items=settings.sync_max_items_per_run,
            deadline=time.monotonic() + settings.sync_deadline_secs,
        )

    def spend(self, count: int) -> None:
        self.items += count

    @property
    def exhausted(self) -> bool:
        return self.items >= self.max_items or time.monotonic() >= self.deadline


class Periodic:
    """A step a source runs at most once per ``every`` (a full listing), timed in its store.

    ``due`` is true before the first run and when the clock went back; ``ran`` marks a run that
    did the whole step, so one cut short is tried again on the next sync.
    """

    def __init__(
        self, store: ProviderStore, key: str, every: timedelta, clock: Callable[[], datetime]
    ) -> None:
        self._store = store
        self._key = key
        self._every = every
        self._clock = clock

    async def due(self) -> bool:
        last = await self._store.checkpoint(self._key)
        if last is None:
            return True
        elapsed = self._clock() - datetime.fromisoformat(last)
        return not timedelta(0) <= elapsed < self._every

    async def ran(self) -> None:
        await self._store.set_checkpoint(self._key, self._clock().isoformat())


class Checkpoint:
    """How far one ``scope`` (a database, a project, a repo) of a source has been ingested.

    The store keeps it under ``<source>:<scope>``, so pointing a source at another database
    starts that one afresh and clearing the source's checkpoints clears it too.
    """

    def __init__(self, store: ProviderStore, scope: str) -> None:
        self._store = store
        self._scope = scope

    async def get(self) -> str | None:
        return await self._store.checkpoint(self._scope)

    async def advance(self, value: str) -> None:
        """Store ``value`` when it is a later instant than the stored one."""
        if is_after(value, await self.get()):
            await self._store.set_checkpoint(self._scope, value)
