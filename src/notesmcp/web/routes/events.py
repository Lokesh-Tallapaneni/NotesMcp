"""Server-Sent Events stream and the shared background-task spawner.

``_spawn_bg`` lives here (rather than in each caller) because every
long-running fan-out — sync-all, per-source sync, webhook-triggered sync,
dashboard on-access kick — is bounded by the same process-wide semaphore.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable
from typing import Any, Final

from veloce import (
    JSONResponse,
    Request,
    Response,
    StreamingResponse,
    Veloce,
)

from notesmcp.aggregator.service import MAX_SSE_SUBSCRIBERS
from notesmcp.web.guards import WriteService, require_aggregator

logger = logging.getLogger(__name__)

# SSE heartbeat cadence — keepalives below typical proxy idle timeouts.
SSE_HEARTBEAT_SECS = 30.0

# Concurrency cap on background tasks fanned out by _spawn_bg (sync-all,
# webhook-triggered syncs, dashboard on-access kicks). A burst of provider
# webhooks would otherwise create one task per delivery with no ceiling —
# gate acquisition inside the wrapped coroutine keeps the fleet bounded
# without stalling the request that scheduled it.
_BG_CONCURRENCY: Final[int] = 8


def _log_task_exception(t: asyncio.Task[Any]) -> None:
    # Surface failed background work — sync-all, webhook sync, dashboard
    # kick — that would otherwise disappear silently. Cancellation on
    # shutdown is not an error path.
    if t.cancelled():
        return
    exc = t.exception()
    if exc is not None:
        logger.error(
            "bg_task_failed",
            extra={"exc_class": type(exc).__name__, "task": t.get_name()},
            exc_info=exc,
        )


def _spawn_bg(app: Veloce, coro: Awaitable[Any]) -> None:
    """Fire-and-forget a coroutine gated by the app-wide background semaphore.

    The semaphore + task set live on ``app.state`` so multiple registered
    modules (webhooks, sources, dashboard) share one bounded fleet.
    """
    if not hasattr(app.state, "bg_semaphore"):
        app.state.bg_semaphore = asyncio.Semaphore(_BG_CONCURRENCY)

    async def _gated() -> None:
        async with app.state.bg_semaphore:
            await coro

    task = asyncio.create_task(_gated())
    bg: set[asyncio.Task[Any]] = app.state.bg_tasks
    bg.add(task)
    task.add_done_callback(bg.discard)
    task.add_done_callback(_log_task_exception)


def register(app: Veloce) -> None:
    """Mount the SSE stream and ensure the shared bg semaphore exists."""
    svc: WriteService = app.state.service
    if not hasattr(app.state, "bg_semaphore"):
        app.state.bg_semaphore = asyncio.Semaphore(_BG_CONCURRENCY)

    # SSE stream is one long-lived connection per subscriber; counting it
    # against a per-minute request budget would 429 anyone the moment they
    # refresh. Subscription cap lives in ``subscribe_events`` inside
    # AggregatorService (MAX_SSE_SUBSCRIBERS).
    @app.get("/api/events", exclude_middleware=["ratelimit"])
    async def _api_events(request: Request) -> Response:
        """Server-Sent Events stream for dashboard push notifications."""
        agg = require_aggregator(svc, what="events")
        # Gate at the route boundary so an over-cap client sees a clean 503
        # rather than a 200 followed by a broken stream. The matching check
        # inside `subscribe_events` stays as defence-in-depth for non-HTTP
        # subscribers (MCP tools, tests).
        if agg.event_subscriber_count() >= MAX_SSE_SUBSCRIBERS:
            return JSONResponse(
                {
                    "code": "too_many_subscribers",
                    "message": "sse subscriber cap reached",
                    "max": MAX_SSE_SUBSCRIBERS,
                },
                status_code=503,
            )

        async def _stream() -> Any:
            # `request.is_disconnected()` is dead code in this Veloce build
            # (always returns False). Disconnect is detected by the ASGI
            # server raising on the next yield; the `async with` cleanup then
            # removes the subscriber.
            async with agg.subscribe_events() as queue:
                yield b"event: connected\ndata: {}\n\n"
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=SSE_HEARTBEAT_SECS)
                    except TimeoutError:
                        yield b": keepalive\n\n"
                    else:
                        event_type = str(event.get("type") or "message")
                        payload = json.dumps(event)
                        yield f"event: {event_type}\ndata: {payload}\n\n".encode()

        return StreamingResponse(
            _stream(),
            content_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )


__all__ = ["SSE_HEARTBEAT_SECS", "_BG_CONCURRENCY", "_spawn_bg", "register"]
