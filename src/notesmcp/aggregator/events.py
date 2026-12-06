"""SSE event bus — per-subscriber bounded queue, drop-on-slow-consumer fanout."""

from __future__ import annotations

import asyncio
import contextvars
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

from notesmcp.core.errors import AdapterError

logger = logging.getLogger(__name__)

# Per-subscriber SSE queue size. Sized for one webhook burst per source plus
# headroom; slow consumers see drops logged rather than back-pressure on the
# publisher.
SSE_QUEUE_MAXSIZE = 64

# Hard cap on concurrent SSE subscribers — refuses new connections beyond this
# so a connection flood (or a ghost-subscriber accumulation) cannot exhaust
# memory.
MAX_SSE_SUBSCRIBERS = 200

# Sentinel pushed to every subscriber on shutdown; the SSE route ends the stream when it sees it.
SHUTDOWN_EVENT = "__shutdown__"


class EventBus:
    """In-memory, per-process fanout to bounded per-subscriber SSE queues."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        # Per task context, so a bulk operation folds only its own events, not other requests'.
        self._folded: contextvars.ContextVar[list[int] | None] = contextvars.ContextVar(
            f"folded_item_changes_{id(self)}", default=None
        )

    def subscriber_count(self) -> int:
        return len(self._subscribers)

    async def publish(self, event: dict[str, Any]) -> None:
        """Broadcast an event to every connected SSE subscriber (see ``publish_nowait``)."""
        self.publish_nowait(event)

    def publish_nowait(self, event: dict[str, Any]) -> None:
        """Broadcast without awaiting.

        Non-blocking: a full subscriber queue logs a warning and drops the
        event for that subscriber so a slow client cannot stall the publisher.
        """
        folded = self._folded.get()
        if folded is not None and event.get("type") == "item_changed":
            folded[0] += 1
            return
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning(
                    "sse_subscriber_slow",
                    extra={"queue_size": q.qsize(), "dropped_event_type": event.get("type")},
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

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        """Yield a per-connection event queue; the queue is unregistered on exit."""
        if len(self._subscribers) >= MAX_SSE_SUBSCRIBERS:
            raise AdapterError(
                backend="aggregator",
                message=(
                    f"sse subscriber cap reached ({MAX_SSE_SUBSCRIBERS}); refusing new subscriber"
                ),
            )
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=SSE_QUEUE_MAXSIZE)
        self._subscribers.add(q)
        try:
            yield q
        finally:
            self._subscribers.discard(q)


__all__ = ["MAX_SSE_SUBSCRIBERS", "SHUTDOWN_EVENT", "SSE_QUEUE_MAXSIZE", "EventBus"]
