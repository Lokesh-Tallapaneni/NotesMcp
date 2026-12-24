"""WebSocket push channel for agent-to-agent messages.

Companion to the REST/MCP surface in ``notesmcp.web.api.agents``. A caller
subscribes to ``/api/v1/agents/ws?token=nmcp_<prefix>.<secret>`` and receives one
JSON frame per incoming ``agent_message`` addressed to their identity:

    {"id": "<message_id>", "from_prefix": "<sender_prefix>"}

Bodies are intentionally omitted — subscribers fetch them via
``receive_messages`` so this channel stays lightweight and single-purpose.

Auth model matches ``build_api_key_gate`` (the HTTP middleware does not run
on WebSocket upgrades, so this handler repeats the trust decisions and shares
its loopback check, including the ``NOTESMCP_TRUST_PROXY_HEADERS`` XFF rule):

- loopback caller without a token → identity ``__local__`` (not from a web page on another
  site, and not when ``NOTESMCP_REQUIRE_AUTH`` is set)
- loopback caller with a token → verified identity (real prefix)
- non-loopback caller: token required; invalid/missing token → close 4001

Token is read from ``Authorization: Bearer …`` / ``X-NotesMCP-API-Key``
headers first and ``?token=`` query only as a fallback. Prefer headers —
query strings routinely land in reverse-proxy access logs, headers do not.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Final

from veloce import APIRouter, WebSocket, WebSocketDisconnect

from notesmcp.agents.messaging import (
    AGENT_MESSAGE_EVENT_TYPE,
    LOOPBACK_PREFIX,
)
from notesmcp.aggregator import MAX_SSE_SUBSCRIBERS, AggregatorService
from notesmcp.security.api_key_middleware import keyless_mcp_actor
from notesmcp.security.api_keys import has_any_active_key, verify
from notesmcp.security.browser_guard import cross_site_refusal, host_refusal
from notesmcp.security.middleware import network_refusal
from notesmcp.security.request_context import agents_present
from notesmcp.security.trust import request_policy
from notesmcp.web import state as app_state

logger = logging.getLogger(__name__)

# Match the SSE / MCP error taxonomy; used in the 4001 close payload.
_CLOSE_INVALID_TOKEN: Final[int] = 4001
_CLOSE_NO_KEYS: Final[int] = 4003
_CLOSE_BROWSER_REFUSED: Final[int] = 4403
# RFC 6455 1013 "Try Again Later" — server temporarily overloaded. Used
# when the aggregator's subscriber pool is full so the client backs off
# rather than reconnect-storming.
_CLOSE_TOO_MANY_SUBSCRIBERS: Final[int] = 1013
# An idle socket re-checks its key this often, so a revoked key is cut off without a send.
_KEY_RECHECK_SECS: Final[float] = 60.0


def _token_from_ws(ws: WebSocket) -> str | None:
    """Prefer headers over query string; the latter leaks to access logs."""
    headers = ws.headers
    auth = headers.get("authorization")
    if auth and auth.strip():
        return str(auth)
    x_key = headers.get("x-notesmcp-api-key")
    if x_key and x_key.strip():
        return str(x_key)
    raw = ws.query_params.get("token")
    if raw and raw.strip():
        return str(raw)
    return None


router = APIRouter(prefix="/messages", tags=["messages", "ws"])


@router.websocket("/ws")
async def agents_ws(ws: WebSocket) -> None:
    # Veloce 0.13+ stamps ``ws.app`` on connection, mirroring ``request.app``.
    svc: AggregatorService = app_state.service(ws.app)
    cache = svc.cache

    # The upgrade never passes the HTTP gate, so the IP and origin allowlists are checked here.
    store = app_state.access_settings_store(ws.app)
    if store is not None and network_refusal(ws, await store.snapshot()) is not None:
        await ws.accept()
        await ws.close(code=_CLOSE_BROWSER_REFUSED, reason="forbidden")
        return

    token = _token_from_ws(ws)
    policy = request_policy(ws)
    loopback = policy.is_local(ws.client, ws.headers)
    prefix: str | None = None

    # Accept before close so the framed 4001 / 4003 reaches the browser.
    # ASGI-conformant behavior for close-before-accept is HTTP 403 with no
    # differentiating info (the frame channel does not exist until the 101
    # upgrade completes), and browser JS `new WebSocket(...)` cannot tell
    # the 4001 (invalid_key) vs 4003 (no_keys) case apart from a bare 403.
    # Costs one extra ASGI message but preserves the reconnect-steering
    # signal the client needs.
    if token is not None:
        key = await verify(cache, token=token)
        if key is None:
            await ws.accept()
            await ws.close(code=_CLOSE_INVALID_TOKEN, reason="invalid_api_key")
            return
        prefix = key.prefix
    elif loopback and not policy.require_auth:
        # Same trust model as the HTTP gate — loopback callers without a key fall back to the
        # reserved identity, unless a web page is the one asking (browsers always send Origin).
        reason = host_refusal(ws.headers, allowed=policy.allowed_hosts) or cross_site_refusal(
            ws.headers
        )
        if reason is not None:
            await ws.accept()
            await ws.close(code=_CLOSE_BROWSER_REFUSED, reason="browser_request_refused")
            return
        # A keyless MCP agent is named per MCP session; with that session's id the push channel
        # reads the same inbox as its receive_messages.
        session = ws.headers.get("mcp-session-id")
        if session is None and await agents_present(ws):
            # The person's inbox: with agents running here, this computer alone is not the person.
            await ws.accept()
            await ws.close(code=_CLOSE_INVALID_TOKEN, reason="missing_api_key")
            return
        if session is not None and not await app_state.mcp_sessions(ws.app).is_live(session):
            # The identity is derived from the id, so only an id /mcp issued names an inbox.
            await ws.accept()
            await ws.close(code=_CLOSE_INVALID_TOKEN, reason="unknown_mcp_session")
            return
        prefix = keyless_mcp_actor(session).prefix if session else LOOPBACK_PREFIX
    else:
        await ws.accept()
        if not await has_any_active_key(cache):
            await ws.close(code=_CLOSE_NO_KEYS, reason="no_api_keys")
        else:
            await ws.close(code=_CLOSE_INVALID_TOKEN, reason="missing_api_key")
        return

    # Same subscriber cap the HTTP SSE stream enforces (/api/v1/events). WS
    # opens its own queue via svc.subscribe_events(), so an uncapped WS
    # surface would let 10k connections each hold a fan-out queue that
    # every published event pushes to. Reject at 1013 (Try Again Later)
    # before the subscription attaches so the browser sees a clean
    # rejection instead of a hung upgrade.
    if svc.event_subscriber_count() >= MAX_SSE_SUBSCRIBERS:
        await ws.accept()
        await ws.close(code=_CLOSE_TOO_MANY_SUBSCRIBERS, reason="too_many_subscribers")
        return

    await ws.accept()
    try:
        async with svc.subscribe_events() as queue:
            while True:
                try:
                    event: dict[str, Any] = await asyncio.wait_for(
                        queue.get(), timeout=_KEY_RECHECK_SECS
                    )
                except TimeoutError:
                    event = {}
                # A key revoked after connecting stops the socket: checked while idle and per send.
                if token is not None and await verify(cache, token=token) is None:
                    await ws.close(code=_CLOSE_INVALID_TOKEN, reason="invalid_api_key")
                    return
                if event.get("type") != AGENT_MESSAGE_EVENT_TYPE:
                    continue
                if event.get("recipient_prefix") != prefix:
                    continue
                await ws.send_json(
                    {
                        "id": event.get("message_id"),
                        "from_prefix": event.get("from_prefix"),
                    }
                )
    except WebSocketDisconnect:
        return


__all__ = ["router"]
