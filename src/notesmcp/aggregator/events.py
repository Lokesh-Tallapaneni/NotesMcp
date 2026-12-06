"""SSE event bus — per-subscriber bounded queue, drop-on-slow-consumer fanout."""

from __future__ import annotations

import asyncio
import contextvars
import logging
from collections import deque
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

from notesmcp.core.errors import TooManySubscribersError

logger = logging.getLogger(__name__)

# Per-subscriber SSE queue size. Sized for one webhook burst per source plus
# headroom; slow consumers see drops logged rather than back-pressure on the
# publisher.
SSE_QUEUE_MAXSIZE = 64

# Hard cap on concurrent SSE subscribers — refuses new connections beyond this
# so a connection flood (or a ghost-subscriber accumulation) cannot exhaust
# memory.
MAX_SSE_SUBSCRIBERS = 200

# Recent events kept so a reconnecting stream (``Last-Event-ID``) gets what it missed.
REPLAY_BUFFER_SIZE = 256

# Seconds an over-cap client is asked to wait before connecting again.
SUBSCRIBER_RETRY_AFTER_SECS = 30

# Sentinel pushed to every subscriber on shutdown; the SSE route ends the stream when it sees it.
SHUTDOWN_EVENT = "__shutdown__"


class EventBus:
    """In-memory, per-process fanout to bounded per-subscriber SSE queues."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        # Every published event gets the next ``seq``; the newest ones are kept for replay.
        self._seq = 0
        self._recent: deque[dict[str, Any]] = deque(maxlen=REPLAY_BUFFER_SIZE)
        # Per task context, so a bulk operation folds only its own events, not other requests'.
        self._folded: contextvars.ContextVar[list[int] | None] = contextvars.ContextVar(
            f"folded_item_changes_{id(self)}", default=None
        )

    @property
    def seq(self) -> int:
        """The ``seq`` of the newest published event (0 before the first)."""
        return self._seq

    def subscriber_count(self) -> int:
        return len(self._subscribers)

    async def publish(self, event: dict[str, Any]) -> None:
        """Broadcast an event to every connected SSE subscriber (see ``publish_nowait``)."""
        self.publish_nowait(event)

    def publish_nowait(self, event: dict[str, Any]) -> None:
        """Broadcast without awaiting.

        Non-blocking: a slow client cannot stall the publisher. A subscriber whose queue is full
        has its queue replaced by one ``resync`` change carrying the number of events it missed,
        so it refetches instead of showing lists that silently lack those changes.
        """
        folded = self._folded.get()
        if folded is not None and event.get("type") == "item_changed":
            folded[0] += 1
            return
        self._seq += 1
        event = {**event, "seq": self._seq}
        self._recent.append(event)
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                held, closing = _drain(q)
                missed = held + 1
                q.put_nowait(_resync(missed, self._seq))
                if closing:
                    q.put_nowait({"type": SHUTDOWN_EVENT})
                logger.warning(
                    "sse_subscriber_slow",
                    extra={"missed_events": missed, "dropped_event_type": event.get("type")},
                )

    @contextmanager
    def coalesce_item_changes(self) -> Iterator[None]:
        """Fold the ``item_changed`` events published inside the block into one with a ``count``.

        A bulk operation changes up to a thousand items; one event each would fill a subscriber's
        queue and drop the rest. Other event types pass through unchanged.
        """
        if self._folded.get() is not None:  # already folding: the outer block publishes
            yield
            return
        counter = [0]
        token = self._folded.set(counter)
        try:
            yield
        finally:
            self._folded.reset(token)
            if counter[0]:
                self.publish_nowait({"type": "item_changed", "op": "bulk", "count": counter[0]})

    def close(self) -> None:
        """Tell every subscriber the server is shutting down so its stream can end cleanly."""
        for q in list(self._subscribers):
            if q.full():
                q.get_nowait()
            q.put_nowait({"type": SHUTDOWN_EVENT})

    def _missed_since(self, last_seq: int) -> list[dict[str, Any]]:
        """The events after ``last_seq``, or one resync when they are no longer all kept."""
        if last_seq >= self._seq:
            # Nothing new, unless the counter restarted with the process (it then starts over).
            return [] if last_seq == self._seq else [_resync(1, self._seq)]
        missed = [e for e in self._recent if e["seq"] > last_seq]
        complete = bool(missed) and missed[0]["seq"] == last_seq + 1
        if complete and len(missed) < SSE_QUEUE_MAXSIZE:
            return missed
        return [_resync(self._seq - last_seq, self._seq)]

    @asynccontextmanager
    async def subscribe(
        self, *, last_seq: int | None = None
    ) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        """Yield a per-connection event queue; the queue is unregistered on exit.

        With ``last_seq`` (the ``seq`` of the last event a reconnecting client saw) the queue
        starts with the events published since, or one resync when those are no longer kept.
        """
        if len(self._subscribers) >= MAX_SSE_SUBSCRIBERS:
            raise TooManySubscribersError(limit=MAX_SSE_SUBSCRIBERS)
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=SSE_QUEUE_MAXSIZE)
        for event in self._missed_since(last_seq) if last_seq is not None else ():
            q.put_nowait(event)
        self._subscribers.add(q)
        try:
            yield q
        finally:
            self._subscribers.discard(q)


def _resync(missed: int, seq: int) -> dict[str, Any]:
    """Tell a subscriber it missed ``missed`` changes and should refetch."""
    return {"type": "item_changed", "op": "resync", "count": missed, "seq": seq}


def _drain(q: asyncio.Queue[dict[str, Any]]) -> tuple[int, bool]:
    """Empty ``q``: how many changes it held (a resync counts what it stood for), and whether
    the shutdown sentinel was among them."""
    held, closing = 0, False
    while not q.empty():
        event = q.get_nowait()
        if event.get("type") == SHUTDOWN_EVENT:
            closing = True
        elif event.get("type") == "item_changed":
            held += int(event.get("count") or 1)
        else:
            held += 1
    return held, closing


__all__ = [
    "MAX_SSE_SUBSCRIBERS",
    "REPLAY_BUFFER_SIZE",
    "SHUTDOWN_EVENT",
    "SSE_QUEUE_MAXSIZE",
    "SUBSCRIBER_RETRY_AFTER_SECS",
    "EventBus",
]
