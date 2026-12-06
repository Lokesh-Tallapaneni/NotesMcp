"""Per-run limits and checkpoints shared by the remote sources."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.providers.timestamps import parse_iso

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
    def from_settings(cls, settings: Settings) -> SyncBudget:
        return cls(
            max_items=settings.sync_max_items_per_run,
            deadline=time.monotonic() + settings.sync_deadline_secs,
        )

    def spend(self, count: int) -> None:
        self.items += count

    @property
    def exhausted(self) -> bool:
        return self.items >= self.max_items or time.monotonic() >= self.deadline


class Checkpoint:
    """One source's (or repo's) ingest high-water mark, persisted in the unified cache."""

    def __init__(self, cache: UnifiedCache, key: str) -> None:
        self._cache = cache
        self._key = key

    @classmethod
    def for_source(cls, cache: UnifiedCache, source: str, scope: str) -> Checkpoint:
        """The checkpoint of one ``scope`` (a database, a project, a repo) of ``source``.

        The key starts with the source name, which is how ``clear_sync_checkpoints`` finds it,
        and names the scope, so pointing a source at another database starts that one afresh.
        """
        return cls(cache, f"{source}:{scope}")

    async def get(self) -> str | None:
        return await self._cache.get_sync_checkpoint(self._key)

    async def advance(self, value: str) -> None:
        """Store ``value`` when it is a later instant than the stored one."""
        if is_after(value, await self.get()):
            await self._cache.set_sync_checkpoint(self._key, value)
