"""In-process wake-up registry for receive_messages waiters.

Each receiver prefix gets one ``asyncio.Event``. ``send_message`` sets the
recipient's event after the SQLite commit; ``receive_messages(wait_secs > 0)``
awaits the event with a timeout. Multiple concurrent waiters on the same
prefix all wake on a single send (the writer sets-and-clears the event so
new waiters block again immediately).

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


class WakeRegistry:
    """Lazy per-prefix ``asyncio.Event`` map for receiver wake-up."""

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}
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

    @asynccontextmanager
    async def waiting(self, prefix: str) -> AsyncIterator[asyncio.Event]:
        """Subscribe for the duration of a wait; the entry cannot be trimmed while waited on."""
        event = self.subscribe(prefix)
        self._waiting[prefix] += 1
        try:
            yield event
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
        event.set()
        event.clear()

    def wake_all(self) -> None:
        """Wake every waiting receiver (used on shutdown so long-polls return at once)."""
        self.closing = True
        for event in list(self._events.values()):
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


__all__ = ["WakeRegistry"]
