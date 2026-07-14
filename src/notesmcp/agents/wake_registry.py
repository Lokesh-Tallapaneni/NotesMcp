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


class WakeRegistry:
    """Lazy per-prefix ``asyncio.Event`` map for receiver wake-up."""

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}

    def subscribe(self, prefix: str) -> asyncio.Event:
        """Return (or lazily create) the event that signals new mail for ``prefix``."""
        event = self._events.get(prefix)
        if event is None:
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


__all__ = ["WakeRegistry"]
