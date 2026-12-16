"""In-process wake-up registry for receive_messages waiters.

Each receiver prefix gets one ``asyncio.Event`` and a wake count. ``send_message`` wakes the
recipient after the commit; a waiter holds a ``Wakeup`` from ``waiting()`` and awaits it with a
timeout. Every waiter on the prefix wakes on a single send, and a wake that lands while a waiter
is still reading its inbox (before it awaits) is counted, so its next ``wait()`` returns at once.

Single-process only — if the deploy ever splits into multiple workers, swap
this for a Redis pub/sub adapter. ``messaging.py`` does not need to change.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

# Cap the per-prefix Event map so short-lived agents (test suite, rotating
# tokens) don't leak memory over long process lifetimes. Same drop-oldest-
# half strategy as _LOGIN_FAILURES — dict is
# insertion-ordered on py3.7+, so `list(...)` gives us LRU-ish order
# cheaply. Preserves the most-recent half against churn.
_MAX_EVENTS: Final[int] = 1024


class Wakeup:
    """One waiter's view of a prefix: ``wait()`` returns for each wake it has not seen yet."""

    def __init__(self, registry: WakeRegistry, prefix: str) -> None:
        self._registry = registry
        self._prefix = prefix
        self._event = registry.subscribe(prefix)
        self._seen = registry.wake_count(prefix)

    async def wait(self) -> None:
        """Return once a wake has come since the last ``wait()`` (or since ``waiting()``)."""
        if self._registry.wake_count(self._prefix) == self._seen:
            await self._event.wait()
        self._seen = self._registry.wake_count(self._prefix)


class WakeRegistry:
    """Lazy per-prefix ``asyncio.Event`` map for receiver wake-up."""

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}
        self._wakes: Counter[str] = Counter()
        self._waiting: Counter[str] = Counter()
        self.closing = False

    def subscribe(self, prefix: str) -> asyncio.Event:
        """Return (or lazily create) the event that signals new mail for ``prefix``."""
        event = self._events.get(prefix)
        if event is None:
            self._trim_if_full()
            event = asyncio.Event()
            self._events[prefix] = event
        return event

    def wake_count(self, prefix: str) -> int:
        """How many times ``prefix`` has been woken (since its entry was created)."""
        return self._wakes[prefix]

    @asynccontextmanager
    async def waiting(self, prefix: str) -> AsyncIterator[Wakeup]:
        """Subscribe for the duration of a wait; the entry cannot be trimmed while waited on.

        Enter it before reading the inbox: a wake that lands during the read is not lost.
        """
        self._waiting[prefix] += 1
        try:
            yield Wakeup(self, prefix)
        finally:
            self._waiting[prefix] -= 1
            if self._waiting[prefix] <= 0:
                del self._waiting[prefix]

    def wake(self, prefix: str) -> None:
        """Signal every receiver currently awaiting ``prefix``.

        Set-then-clear so the event acts as a one-shot fan-out: all coroutines
        currently suspended on ``event.wait()`` resume, but the very next
        ``subscribe(...).wait()`` blocks again until the next ``wake``.
        """
        event = self._events.get(prefix)
        if event is None:
            return
        self._wakes[prefix] += 1
        event.set()
        event.clear()

    def wake_all(self) -> None:
        """Wake every waiting receiver (used on shutdown so long-polls return at once)."""
        self.closing = True
        for prefix, event in list(self._events.items()):
            self._wakes[prefix] += 1
            event.set()
            event.clear()

    def _trim_if_full(self) -> None:
        """Approximate-LRU: at cap, drop the oldest half of entries.

        Only fires on new-prefix insertion, so hot prefixes stay in place.
        Prefixes with a suspended waiter (``waiting()``) are never dropped, or the
        waiter would miss its wake-up and turn into a timeout. A dropped prefix that
        later re-subscribes just gets a fresh Event.
        """
        if len(self._events) < _MAX_EVENTS:
            return
        to_drop = len(self._events) - (_MAX_EVENTS // 2)
        droppable = [key for key in self._events if key not in self._waiting]
        for old_key in droppable[:to_drop]:
            self._events.pop(old_key, None)
            self._wakes.pop(old_key, None)


__all__ = ["WakeRegistry", "Wakeup"]
