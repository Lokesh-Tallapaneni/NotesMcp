"""Per-source write locks, created on first use, and per-key locks dropped when idle."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager


class LockRegistry:
    """One ``asyncio.Lock`` per name (a source, or a repeating task's id), created on first use.

    Looking up a name that has no lock yet (a source configured after startup) creates one, so a
    caller can always ``async with locks[name]`` and never hit a ``KeyError``.
    """

    def __init__(self, names: Iterable[str] = ()) -> None:
        self._locks: dict[str, asyncio.Lock] = {name: asyncio.Lock() for name in names}

    def __getitem__(self, name: str) -> asyncio.Lock:
        return self._locks.setdefault(name, asyncio.Lock())

    def __setitem__(self, name: str, lock: asyncio.Lock) -> None:
        self._locks[name] = lock

    def __contains__(self, name: object) -> bool:
        return name in self._locks

    def __len__(self) -> int:
        return len(self._locks)


class KeyedLocks:
    """One lock per key (a repeating task's id) that lives only while someone holds or awaits it.

    The keys are unbounded, so an idle lock is dropped; always take one with ``holding``.
    """

    def __init__(self) -> None:
        self._locks: dict[str, tuple[asyncio.Lock, int]] = {}

    @asynccontextmanager
    async def holding(self, key: str) -> AsyncIterator[None]:
        lock, users = self._locks.get(key, (asyncio.Lock(), 0))
        self._locks[key] = (lock, users + 1)
        try:
            async with lock:
                yield
        finally:
            lock, users = self._locks[key]
            if users == 1:
                del self._locks[key]
            else:
                self._locks[key] = (lock, users - 1)

    def __len__(self) -> int:
        return len(self._locks)


__all__ = ["KeyedLocks", "LockRegistry"]
