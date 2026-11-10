"""In-process wake-up registry for agent_recv waiters.

Each receiver prefix gets one ``asyncio.Event``. ``agent_send`` sets the
recipient's event after the SQLite commit; ``agent_recv(wait_secs > 0)``
awaits the event with a timeout. Multiple concurrent waiters on the same
prefix all wake on a single send (the writer sets-and-clears the event so
new waiters block again immediately).

Single-process only — if the deploy ever splits into multiple workers, swap
this for a Redis pub/sub adapter. ``messaging.py`` does not need to change.
"""

from __future__ import annotations

import asyncio
from typing import Final

# Cap the per-prefix Event map so short-lived agents (test suite, rotating
# tokens) don't leak memory over long process lifetimes. Same drop-oldest-
# half strategy as _LOGIN_FAILURES and _WEBHOOK_DELIVERY_SEEN — dict is
# insertion-ordered on py3.7+, so `list(...)` gives us LRU-ish order
# cheaply. Preserves the most-recent half against churn.
_MAX_EVENTS: Final[int] = 1024


class WakeRegistry:
    """Lazy per-prefix ``asyncio.Event`` map for receiver wake-up."""

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}

    def subscribe(self, prefix: str) -> asyncio.Event:
        """Return (or lazily create) the event that signals new mail for ``prefix``."""
        event = self._events.get(prefix)
        if event is None:
            self._trim_if_full()
            event = asyncio.Event()
            self._events[prefix] = event
        return event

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
        for event in list(self._events.values()):
            event.set()
            event.clear()

    def _trim_if_full(self) -> None:
        """Approximate-LRU: at cap, drop the oldest half of entries.

        Only fires on new-prefix insertion, so hot prefixes stay in place.
        The event objects being dropped have no active waiters by construction
        (an Event with a waiter was set-and-cleared by the last ``wake``, so
        the waiter has already resumed and released the reference). A prefix
        we drop that later re-subscribes just gets a fresh Event.
        """
        if len(self._events) < _MAX_EVENTS:
            return
        to_drop = len(self._events) - (_MAX_EVENTS // 2)
        for old_key in list(self._events)[:to_drop]:
            self._events.pop(old_key, None)


__all__ = ["WakeRegistry"]
