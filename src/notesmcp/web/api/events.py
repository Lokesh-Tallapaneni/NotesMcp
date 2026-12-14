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
    APIRouter,
    JSONResponse,
    Request,
    Response,
    StreamingResponse,
    Veloce,
)

from notesmcp.aggregator import MAX_SSE_SUBSCRIBERS
from notesmcp.aggregator.events import (
    SHUTDOWN_EVENT,
    SUBSCRIBER_RETRY_AFTER_SECS,
)
from notesmcp.security.scope import current_actor
from notesmcp.services.agent_chat_views import sees_agent_chats
from notesmcp.web import state as app_state
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import ErrorResponse

logger = logging.getLogger(__name__)

# SSE heartbeat cadence — keepalives below typical proxy idle timeouts.
SSE_HEARTBEAT_SECS = 30.0
# How often an idle stream checks that its client is still there.
SSE_DISCONNECT_POLL_SECS = 2.0

# Concurrency cap on background tasks fanned out by _spawn_bg (sync-all,
# webhook-triggered syncs, dashboard on-access kicks). A burst of provider
# webhooks would otherwise create one task per delivery with no ceiling —
# gate acquisition inside the wrapped coroutine keeps the fleet bounded
# without stalling the request that scheduled it.
BG_CONCURRENCY: Final[int] = 8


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


def _spawn_bg(app: Veloce, coro: Awaitable[Any]) -> asyncio.Task[Any]:
    """Run a coroutine in the background, gated by the app-wide background semaphore.

    Returns the task so a caller can wait on it briefly; callers that do not care may ignore it.

    The semaphore + task set live on ``app.state`` so multiple registered
    modules (webhooks, sources, dashboard) share one bounded fleet.
    """

    async def _gated() -> Any:
        async with app_state.bg_semaphore(app):
            return await coro

    task = asyncio.create_task(_gated())
    bg = app_state.bg_tasks(app)
    bg.add(task)
    task.add_done_callback(bg.discard)
    task.add_done_callback(_log_task_exception)
    return task


router = APIRouter(prefix="/events", tags=["events"])


# SSE stream is one long-lived connection per subscriber; counting it
# against a per-minute request budget would 429 anyone the moment they
# refresh. Subscription cap lives in ``subscribe_events`` inside
# AggregatorService (MAX_SSE_SUBSCRIBERS).
@router.get(
    "",
    exclude_middleware=["ratelimit"],
    responses={
        503: {"model": ErrorResponse, "description": "SSE subscriber cap reached"},
    },
)
async def api_events(request: Request, agg: Agg) -> Response:
    """Server-Sent Events stream for dashboard push notifications."""
    # Gate at the route boundary so an over-cap client sees a clean 503
    # rather than a 200 followed by a broken stream. The matching check
    # inside `subscribe_events` stays as defence-in-depth for non-HTTP
    # subscribers (MCP tools, tests).
    if agg.event_subscriber_count() >= MAX_SSE_SUBSCRIBERS:
        return JSONResponse(
            {
                "code": "too_many_subscribers",
                "message": "sse subscriber cap reached",
                "details": {"max": MAX_SSE_SUBSCRIBERS},
            },
            status_code=503,
            headers={"Retry-After": str(SUBSCRIBER_RETRY_AFTER_SECS)},
        )

    last_seq = _last_event_id(request)
    actor = current_actor()
    fence = actor.fence if actor is not None else None
    agent_events = sees_agent_chats()

    async def _stream() -> Any:
        # uvicorn drops writes to a closed connection silently, so a yield never fails for a client
        # that left: the stream must ask. Without this every page load left a subscriber behind
        # until the cap refused new ones.
        loop = asyncio.get_running_loop()
        async with agg.subscribe_events(last_seq=last_seq) as queue:
            # Replayed events are numbered up to here; a page that has just refetched skips them.
            yield f"event: connected\ndata: {json.dumps({'seq': agg.event_seq()})}\n\n".encode()
            last_write = loop.time()
            while True:
                if await request.is_disconnected():
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=SSE_DISCONNECT_POLL_SECS)
                except TimeoutError:
                    if loop.time() - last_write >= SSE_HEARTBEAT_SECS:
                        last_write = loop.time()
                        yield b": keepalive\n\n"
                else:
                    last_write = loop.time()
                    if event.get("type") == SHUTDOWN_EVENT:
                        return
                    shown = await agg.event_for(event, fence, agent_events=agent_events)
                    if shown is None:
                        continue
                    event = shown
                    event_type = str(event.get("type") or "message")
                    payload = json.dumps(event)
                    # The id lets a reconnecting EventSource ask for what it missed (Last-Event-ID).
                    frame_id = f"id: {event['seq']}\n" if "seq" in event else ""
                    yield f"{frame_id}event: {event_type}\ndata: {payload}\n\n".encode()

    return StreamingResponse(
        _stream(),
        content_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


def _last_event_id(request: Request) -> int | None:
    """The ``seq`` a reconnecting client last saw; a header that is not a count is ignored."""
    raw = request.headers.get("last-event-id", "").strip()
    return int(raw) if raw.isdigit() else None


__all__ = ["BG_CONCURRENCY", "SSE_HEARTBEAT_SECS", "_spawn_bg", "router"]
