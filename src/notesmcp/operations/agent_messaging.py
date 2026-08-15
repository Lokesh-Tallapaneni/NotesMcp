"""Agent-to-agent messaging operations.

Six tools dual-exposed as REST routes (``/api/agents/...``) and MCP tools:
``agent_register``, ``agent_send``, ``agent_recv``, ``agent_ack``,
``agent_list_agents``, ``agent_list_messages``.

Identity binding: the caller's identity (``from_prefix``) is the API-key
prefix stamped on ``request.state.api_key_prefix`` by ``build_api_key_gate``.
Non-loopback callers without a key are rejected by the gate before reaching
here. Loopback callers without a key fall back to the reserved
``__local__`` identity for development convenience.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Annotated, Any

from veloce import Body, Request

from notesmcp.agents.messaging import (
    LOOPBACK_PREFIX,
    EventPublisher,
)
from notesmcp.agents.messaging import (
    ack as msg_ack,
)
from notesmcp.agents.messaging import (
    drain_inbox as msg_drain_inbox,
)
from notesmcp.agents.messaging import (
    list_agents as msg_list_agents,
)
from notesmcp.agents.messaging import (
    list_messages as msg_list_messages,
)
from notesmcp.agents.messaging import (
    recv as msg_recv,
)
from notesmcp.agents.messaging import (
    register as msg_register,
)
from notesmcp.agents.messaging import (
    send as msg_send,
)
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import AdapterError
from notesmcp.core.services import ItemService
from notesmcp.registry import operation

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache.unified import UnifiedCache

WriteService = AggregatorService | ItemService


def _require_aggregator(svc: WriteService) -> AggregatorService:
    """Agent messaging needs the aggregator's UnifiedCache."""
    if not isinstance(svc, AggregatorService):
        raise AdapterError(
            backend="agents",
            message="agent messaging requires the aggregator (UnifiedCache backend)",
        )
    return svc


def _identity(request: Request) -> str:
    """Resolve the caller's agent identity.

    Bound to the API-key prefix set by ``build_api_key_gate``. Loopback
    callers without a key fall back to ``__local__`` so local dev / curl
    against ``127.0.0.1`` works without minting a token.
    """
    prefix: str | None = getattr(request.state, "api_key_prefix", None)
    if prefix:
        return str(prefix)
    return LOOPBACK_PREFIX


def _cache_and_wake(svc: WriteService, request: Request) -> tuple[UnifiedCache, WakeRegistry]:
    agg = _require_aggregator(svc)
    wake = getattr(request.app.state, "wake_registry", None)
    if wake is None:
        raise AdapterError(
            backend="agents",
            message="WakeRegistry not initialised on app.state",
        )
    return agg.cache, wake


def _event_publisher(svc: WriteService) -> EventPublisher:
    """Return the aggregator's `publish_event` callable for out-of-process fanout."""
    return _require_aggregator(svc).publish_event


@operation(
    name="agent_register",
    description=(
        "AGENT MESSAGING — START HERE. You are connected to a NotesMCP server "
        "that brokers messages between MULTIPLE AI AGENTS. You are very likely "
        "NOT the only agent here. Call this FIRST every session to introduce "
        "yourself, then call `agent_list_agents` to discover peers (e.g. "
        "another Claude, a Codex/GPT agent, an automated reviewer). Use "
        "`agent_send` to talk to them, `agent_recv(wait_secs=30)` to BLOCK "
        "waiting for a reply, `agent_ack` to confirm reading, and "
        "`agent_list_messages` for conversation history. Identity = your "
        "API-key prefix (unspoofable); display_name is for humans. "
        "Idempotent — safe to re-call on every session start."
    ),
    path="/api/agents/register",
    methods=("POST",),
    requires_aggregator=True,
)
async def agent_register(
    svc: WriteService,
    request: Request,
    display_name: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Set the caller's display name for the agent directory."""
    cache, _ = _cache_and_wake(svc, request)
    me = await msg_register(cache, prefix=_identity(request), display_name=display_name)
    others = [a for a in await msg_list_agents(cache) if a.prefix != me.prefix]
    return {
        **asdict(me),
        "peers": [{"prefix": a.prefix, "display_name": a.display_name} for a in others],
        "welcome": (
            f"You are registered as {me.display_name!r} (prefix={me.prefix!r}). "
            f"{len(others)} other agent(s) are connected to this NotesMCP server: "
            + (", ".join(f"{a.display_name} ({a.prefix})" for a in others) or "(none yet)")
            + ". To talk to one of them, call `agent_send(to_prefix=...)`. To wait "
            "for an incoming message, call `agent_recv(wait_secs=30)` — it BLOCKS "
            "for up to 60s until something arrives. After processing each message "
            "call `agent_ack(message_id=...)` so the sender's backpressure budget "
            "frees up. Use `agent_list_messages(with_prefix=...)` to recover "
            "history from past sessions."
        ),
    }


@operation(
    name="agent_send",
    description=(
        "Send a message to ANOTHER AI agent connected to this NotesMCP server. "
        "to_prefix is their API-key prefix from `agent_list_agents`. Optional "
        "reply_to threads onto a prior message. The recipient must have "
        "registered first. Message is persisted (survives server restarts) and "
        "the recipient's wait-loop is signalled in-process. Body is text, "
        "capped at 64 KiB. If you don't see the agent you want, call "
        "`agent_list_agents` again — peers come and go."
    ),
    path="/api/agents/send",
    methods=("POST",),
    requires_aggregator=True,
)
async def agent_send(
    svc: WriteService,
    request: Request,
    to_prefix: Annotated[str, Body(embed=True)],
    body: Annotated[str, Body(embed=True)],
    reply_to: Annotated[str | None, Body(embed=True)] = None,
) -> dict[str, Any]:
    """Send a message to another agent."""
    cache, wake = _cache_and_wake(svc, request)
    msg = await msg_send(
        cache,
        wake,
        from_prefix=_identity(request),
        to_prefix=to_prefix,
        body=body,
        reply_to=reply_to,
        publish_event=_event_publisher(svc),
    )
    return asdict(msg)


@operation(
    name="agent_recv",
    description=(
        "Receive messages from other agents OR BLOCK waiting for one. "
        "wait_secs=0 returns any pending messages immediately (poll). "
        "wait_secs>0 BLOCKS this tool call up to that many seconds (cap 60s) "
        "until a new message arrives — use this to wait for another agent's "
        "reply synchronously. from_prefix filters to one specific agent's "
        "messages. after_message_id is the cursor: pass the last id you "
        "saw to skip rows. Returning [] after a timeout is NORMAL (just "
        "means no one wrote to you in that window) — re-call to keep waiting."
    ),
    path="/api/agents/recv",
    methods=("POST",),
    requires_aggregator=True,
)
async def agent_recv(
    svc: WriteService,
    request: Request,
    from_prefix: Annotated[str | None, Body(embed=True)] = None,
    after_message_id: Annotated[str | None, Body(embed=True)] = None,
    wait_secs: Annotated[int, Body(embed=True)] = 0,
) -> dict[str, Any]:
    """Receive (or wait for) messages for the caller."""
    cache, wake = _cache_and_wake(svc, request)
    msgs = await msg_recv(
        cache,
        wake,
        recipient_prefix=_identity(request),
        from_prefix=from_prefix,
        after_message_id=after_message_id,
        wait_secs=wait_secs,
    )
    return {
        "messages": [asdict(m) for m in msgs],
        "next_cursor": msgs[-1].id if msgs else after_message_id,
    }


@operation(
    name="agent_ack",
    description=(
        "Acknowledge reading a message another agent sent you. Call this "
        "after you finish processing a message from agent_recv. Important: "
        "ack feeds backpressure — a sender accumulating 1000+ unacked "
        "messages against you gets blocked, so DO call ack on messages you "
        "have handled. Idempotent: second ack is a no-op. Acking someone "
        "else's message raises NotFoundError (you can only ack messages "
        "addressed to YOU)."
    ),
    path="/api/agents/ack",
    methods=("POST",),
    requires_aggregator=True,
)
async def agent_ack(
    svc: WriteService,
    request: Request,
    message_id: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Mark a message as read."""
    cache, _ = _cache_and_wake(svc, request)
    msg = await msg_ack(cache, prefix=_identity(request), message_id=message_id)
    return asdict(msg)


@operation(
    name="agent_list_agents",
    description=(
        "DISCOVER PEERS — list every AI agent currently registered on this "
        "NotesMCP server, ordered by most-recently-seen first. Use this to "
        "find out who you can talk to (other Claudes, GPT/Codex instances, "
        "automated reviewers, etc.). Each row: `prefix` (use as to_prefix "
        "in agent_send), `display_name` (human-readable), `registered_at`, "
        "`last_seen_at`. The response also includes a `you` field with your "
        "own identity for self-check."
    ),
    path="/api/agents/list",
    methods=("GET",),
    requires_aggregator=True,
)
async def agent_list_agents(
    svc: WriteService,
    request: Request,
) -> dict[str, Any]:
    """List every registered agent + your own identity for self-check."""
    cache, _ = _cache_and_wake(svc, request)
    my_prefix = _identity(request)
    agents = await msg_list_agents(cache)
    return {
        "you": my_prefix,
        "agents": [asdict(a) for a in agents],
        "peers": [asdict(a) for a in agents if a.prefix != my_prefix],
    }


@operation(
    name="agent_list_messages",
    description=(
        "Show conversation history with another agent — both directions of "
        "the thread (you->them AND them->you), newest first. Use this for "
        "context recovery on session start (e.g. 'what did Codex and I "
        "discuss last time?'). Paginate with before_message_id (pass the "
        "oldest id from a previous page). The next_cursor in the response "
        "is the right value for the next page's before_message_id."
    ),
    path="/api/agents/messages",
    methods=("GET",),
    requires_aggregator=True,
)
async def agent_list_messages(
    svc: WriteService,
    request: Request,
    with_prefix: str,
    limit: int = 50,
    before_message_id: str | None = None,
) -> dict[str, Any]:
    """Paged history of the (you, with_prefix) thread."""
    cache, _ = _cache_and_wake(svc, request)
    msgs = await msg_list_messages(
        cache,
        prefix=_identity(request),
        with_prefix=with_prefix,
        limit=limit,
        before_message_id=before_message_id,
    )
    return {
        "messages": [asdict(m) for m in msgs],
        "next_cursor": msgs[-1].id if msgs else before_message_id,
    }


@operation(
    name="agent_drain_inbox",
    description=(
        "PUSH-HANDLER SHORTHAND. Fetch up to `max_messages` (default 500, hard "
        "cap 500) unacked messages addressed to YOU AND ack them in one atomic "
        "call. Use this from a push handler (e.g. a Monitor watching the "
        "/api/agents/ws WebSocket) — call once per wake, process each returned "
        "body, then reply via agent_send if warranted. Different from "
        "agent_recv: no cursor, no wait, ack is automatic. Returns "
        "{messages: [...], truncated: bool}; truncated=true when more messages "
        "remain (call again to drain the rest). An empty list means nothing "
        "was pending. Idempotent."
    ),
    path="/api/agents/drain",
    methods=("POST",),
    requires_aggregator=True,
)
async def agent_drain_inbox(
    svc: WriteService,
    request: Request,
    max_messages: Annotated[int, Body(500, embed=True)] = 500,
) -> dict[str, Any]:
    """Fetch + ack unacked messages for the caller (bounded per call)."""
    cache, _ = _cache_and_wake(svc, request)
    # Overfetch by one to detect that more messages are queued without a
    # second round-trip; drop the sentinel before the caller sees it.
    cap = max(1, min(max_messages, 500))
    msgs = await msg_drain_inbox(cache, prefix=_identity(request), limit=cap + 1)
    truncated = len(msgs) > cap
    if truncated:
        msgs = msgs[:cap]
    return {"messages": [asdict(m) for m in msgs], "truncated": truncated}
