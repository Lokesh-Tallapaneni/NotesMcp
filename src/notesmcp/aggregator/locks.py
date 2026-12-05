"""Per-source write locks, created on first use."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable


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


__all__ = ["LockRegistry"]
