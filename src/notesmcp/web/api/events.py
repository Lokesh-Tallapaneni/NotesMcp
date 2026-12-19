"""Server-Sent Events stream."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from veloce import (
    APIRouter,
    JSONResponse,
    Request,
    Response,
    StreamingResponse,
)

from notesmcp.aggregator import MAX_SSE_SUBSCRIBERS
from notesmcp.aggregator.events import (
    SHUTDOWN_EVENT,
    SUBSCRIBER_RETRY_AFTER_SECS,
)
from notesmcp.security.scope import current_actor
from notesmcp.services.agent_chat_access import sees_agent_chats
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import ErrorResponse

logger = logging.getLogger(__name__)

# SSE heartbeat cadence — keepalives below typical proxy idle timeouts.
SSE_HEARTBEAT_SECS = 30.0
# How often an idle stream checks that its client is still there.
SSE_DISCONNECT_POLL_SECS = 2.0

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


__all__ = ["SSE_HEARTBEAT_SECS", "router"]
