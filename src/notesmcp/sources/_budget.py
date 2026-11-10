"""Per-run limits and checkpoints shared by the remote sources."""

from __future__ import annotations

import time
from dataclasses import dataclass

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings

__all__ = ["Checkpoint", "SyncBudget"]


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

    async def get(self) -> str | None:
        return await self._cache.get_sync_checkpoint(self._key)

    async def advance(self, value: str) -> None:
        current = await self.get()
        if current is None or value > current:
            await self._cache.set_sync_checkpoint(self._key, value)
