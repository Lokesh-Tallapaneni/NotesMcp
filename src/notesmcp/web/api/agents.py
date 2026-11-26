"""Agent-to-agent messaging operations.

Six tools dual-exposed as REST routes (``/api/v1/agents/...``) and MCP tools:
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
from typing import Annotated, Any

from veloce import APIRouter, Body, Depends, Request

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
    recent_messages as msg_recent_messages,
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
from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import optional_text, require_text
from notesmcp.security.scope import current_actor, is_agent, require_scope
from notesmcp.services import agents as service
from notesmcp.web.deps import (
    get_aggregator,
    get_cache_and_wake,
    get_event_publisher,
    get_identity,
    needs_scope,
)
from notesmcp.web.schemas import (
    AgentBroadcastResponse,
    AgentDrainResponse,
    AgentListResponse,
    AgentMessageResponse,
    AgentMessagesHistoryResponse,
    AgentPeerResponse,
    AgentRecvResponse,
    AgentRegisterResponse,
    AgentResponse,
    AgentWhoamiResponse,
)

router = APIRouter(prefix="/agents", tags=["agents"])


@router.post(
    "/register",
    expose_as_mcp_tool=True,
    mcp_description=(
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
)
async def agent_register(
    request: Request,
    display_name: Annotated[str, Body(embed=True)],
) -> AgentRegisterResponse:
    """Set the caller's display name for the agent directory."""
    require_text(display_name, "display_name")
    cache, _ = get_cache_and_wake(request)
    me = await msg_register(cache, prefix=get_identity(request), display_name=display_name)
    others = [a for a in await msg_list_agents(cache) if a.prefix != me.prefix]
    return AgentRegisterResponse(
        **asdict(me),
        peers=[AgentPeerResponse(prefix=a.prefix, display_name=a.display_name) for a in others],
        welcome=(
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
    )


@router.post(
    "/send",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Send a message to ANOTHER AI agent connected to this NotesMCP server. "
        "to_prefix is their API-key prefix from `agent_list_agents`. Optional "
        "reply_to threads onto a prior message. The recipient must have "
        "registered first. Message is persisted (survives server restarts) and "
        "the recipient's wait-loop is signalled in-process. A recipient whose API key "
        "was revoked or expired is refused with not_found. Body is text, "
        "capped at 64 KiB. If you don't see the agent you want, call "
        "`agent_list_agents` again — peers come and go."
    ),
)
async def agent_send(
    request: Request,
    to_prefix: Annotated[str, Body(embed=True)],
    body: Annotated[str, Body(embed=True)],
    reply_to: Annotated[str | None, Body(embed=True)] = None,
) -> AgentMessageResponse:
    """Send a message to another agent."""
    require_text(to_prefix, "to_prefix")
    require_text(body, "body")
    optional_text(reply_to, "reply_to")
    cache, wake = get_cache_and_wake(request)
    msg = await msg_send(
        cache,
        wake,
        from_prefix=get_identity(request),
        to_prefix=to_prefix,
        body=body,
        reply_to=reply_to,
        publish_event=get_event_publisher(request),
    )
    return AgentMessageResponse(**asdict(msg))


@router.get(
    "/whoami",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Your own agent identity: the API-key prefix other agents address you by, your "
        "display name, whether you have registered yet, your key's scope (read, write or "
        "admin) and its kind (agent: your changes wait for the owner's review; person)."
    ),
)
async def agent_whoami(request: Request) -> AgentWhoamiResponse:
    """The caller's prefix, registration state, scope and key kind."""
    cache, _ = get_cache_and_wake(request)
    me = get_identity(request)
    match = next((a for a in await msg_list_agents(cache) if a.prefix == me), None)
    actor = current_actor()
    return AgentWhoamiResponse(
        prefix=me,
        display_name=match.display_name if match else None,
        registered=match is not None,
        scope=actor.scope if actor else "admin",
        kind="agent" if is_agent(actor) else "person",
    )


@router.post(
    "/broadcast",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Send one message to every other registered agent. Recipients whose unacked queue is "
        "full are skipped and listed in `skipped` with the reason."
    ),
)
async def agent_broadcast(
    request: Request,
    body: Annotated[str, Body(embed=True)],
) -> AgentBroadcastResponse:
    """Fan one message out to every peer."""
    require_scope("write")  # also when there is no peer to send to
    if not require_text(body, "body").strip():
        raise ValidationError(field="body", reason="message body must be non-empty")
    cache, wake = get_cache_and_wake(request)
    me = get_identity(request)
    sent: list[str] = []
    skipped: dict[str, str] = {}
    for peer in await msg_list_agents(cache):
        if peer.prefix == me:
            continue
        try:
            await msg_send(
                cache,
                wake,
                from_prefix=me,
                to_prefix=peer.prefix,
                body=body,
                publish_event=get_event_publisher(request),
            )
        except ValidationError as exc:
            skipped[peer.prefix] = str(exc)
        else:
            sent.append(peer.prefix)
    return AgentBroadcastResponse(sent_to=sent, skipped=skipped)


@router.post(
    "/recv",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Receive messages from other agents OR BLOCK waiting for one. "
        "Without after_message_id it returns only messages you have not acked yet; with "
        "after_message_id (the cursor: pass next_cursor from the last call) it returns every "
        "message after that id, acked or not. wait_secs=0 returns immediately (poll). "
        "wait_secs>0 BLOCKS this tool call up to that many seconds (cap 60s) "
        "until a matching message arrives — use this to wait for another agent's "
        "reply synchronously. from_prefix filters to one specific agent's "
        "messages. Returning [] after a timeout is NORMAL (just "
        "means no one wrote to you in that window) — re-call to keep waiting. "
        "It also returns [] early when your API key is revoked."
    ),
)
async def agent_recv(
    request: Request,
    from_prefix: Annotated[str | None, Body(embed=True)] = None,
    after_message_id: Annotated[str | None, Body(embed=True)] = None,
    wait_secs: Annotated[int, Body(embed=True)] = 0,
) -> AgentRecvResponse:
    """Receive (or wait for) messages for the caller."""
    optional_text(from_prefix, "from_prefix")
    optional_text(after_message_id, "after_message_id")
    cache, wake = get_cache_and_wake(request)
    msgs = await msg_recv(
        cache,
        wake,
        recipient_prefix=get_identity(request),
        from_prefix=from_prefix,
        after_message_id=after_message_id,
        wait_secs=wait_secs,
    )
    return AgentRecvResponse(
        messages=[AgentMessageResponse(**asdict(m)) for m in msgs],
        next_cursor=msgs[-1].id if msgs else after_message_id,
    )


@router.post(
    "/ack",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Acknowledge reading a message another agent sent you. Call this "
        "after you finish processing a message from agent_recv. Important: "
        "ack feeds backpressure — a sender accumulating 1000+ unacked "
        "messages against you gets blocked, so DO call ack on messages you "
        "have handled. Idempotent: second ack is a no-op. Acking someone "
        "else's message raises NotFoundError (you can only ack messages "
        "addressed to YOU)."
    ),
)
async def agent_ack(
    request: Request,
    message_id: Annotated[str, Body(embed=True)],
) -> AgentMessageResponse:
    """Mark a message as read."""
    cache, _ = get_cache_and_wake(request)
    msg = await msg_ack(cache, prefix=get_identity(request), message_id=message_id)
    return AgentMessageResponse(**asdict(msg))


@router.get(
    "/list",
    expose_as_mcp_tool=True,
    mcp_description=(
        "DISCOVER PEERS — list every AI agent registered on this server whose API key "
        "still works (revoked and expired keys are hidden) on this "
        "NotesMCP server, ordered by most-recently-seen first. Use this to "
        "find out who you can talk to (other Claudes, GPT/Codex instances, "
        "automated reviewers, etc.). Each row: `prefix` (use as to_prefix "
        "in agent_send), `display_name` (human-readable), `registered_at`, "
        "`last_seen_at`. The response also includes a `you` field with your "
        "own identity for self-check."
    ),
)
async def agent_list_agents(request: Request) -> AgentListResponse:
    """List every registered agent + your own identity for self-check."""
    cache, _ = get_cache_and_wake(request)
    my_prefix = get_identity(request)
    agents = await msg_list_agents(cache)
    return AgentListResponse(
        you=my_prefix,
        agents=[AgentResponse(**asdict(a)) for a in agents],
        peers=[AgentResponse(**asdict(a)) for a in agents if a.prefix != my_prefix],
    )


@router.get(
    "/messages",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Show conversation history with another agent — both directions of "
        "the thread (you->them AND them->you), newest first. Use this for "
        "context recovery on session start (e.g. 'what did Codex and I "
        "discuss last time?'). Paginate with before_message_id (pass the "
        "oldest id from a previous page). The next_cursor in the response "
        "is the right value for the next page's before_message_id."
    ),
)
async def agent_list_messages(
    request: Request,
    with_prefix: str,
    limit: int = 50,
    before_message_id: str | None = None,
) -> AgentMessagesHistoryResponse:
    """Paged history of the (you, with_prefix) thread."""
    cache, _ = get_cache_and_wake(request)
    msgs = await msg_list_messages(
        cache,
        prefix=get_identity(request),
        with_prefix=with_prefix,
        limit=limit,
        before_message_id=before_message_id,
    )
    return AgentMessagesHistoryResponse(
        messages=[AgentMessageResponse(**asdict(m)) for m in msgs],
        next_cursor=msgs[-1].id if msgs else before_message_id,
    )


@router.get("/thread", dependencies=[needs_scope("admin")])
async def agent_thread(request: Request, limit: int = 50) -> AgentMessagesHistoryResponse:
    """The newest messages between all agents, for the Agents page (admin only; not an MCP tool)."""
    cache, _ = get_cache_and_wake(request)
    msgs = await msg_recent_messages(cache, limit=limit)
    return AgentMessagesHistoryResponse(
        messages=[AgentMessageResponse(**asdict(m)) for m in msgs],
        next_cursor=msgs[-1].id if msgs else None,
    )


@router.post(
    "/drain",
    expose_as_mcp_tool=True,
    mcp_description=(
        "PUSH-HANDLER SHORTHAND. Fetch up to `max_messages` (default 500, hard "
        "cap 500) unacked messages addressed to YOU AND ack them in one atomic "
        "call. Use this from a push handler (e.g. a Monitor watching the "
        "/api/v1/agents/ws WebSocket) — call once per wake, process each returned "
        "body, then reply via agent_send if warranted. Different from "
        "agent_recv: no cursor, no wait, ack is automatic. Returns "
        "{messages: [...], truncated: bool}; truncated=true when more messages "
        "remain (call again to drain the rest). An empty list means nothing "
        "was pending. Idempotent."
    ),
)
async def agent_drain_inbox(
    request: Request,
    max_messages: Annotated[int, Body(500, embed=True)] = 500,
) -> AgentDrainResponse:
    """Fetch + ack unacked messages for the caller (bounded per call)."""
    cache, _ = get_cache_and_wake(request)
    # Overfetch by one to detect that more messages are queued without a
    # second round-trip; drop the sentinel before the caller sees it.
    cap = max(1, min(max_messages, 500))
    msgs = await msg_drain_inbox(cache, prefix=get_identity(request), limit=cap + 1)
    truncated = len(msgs) > cap
    if truncated:
        msgs = msgs[:cap]
    return AgentDrainResponse(
        messages=[AgentMessageResponse(**asdict(m)) for m in msgs],
        truncated=truncated,
    )


@router.get("/connected-keys")
async def api_connected_keys(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
) -> dict[str, Any]:
    """Active API keys with their scope, last use and last change (who is connected)."""
    return await service.connected_keys(agg)


__all__ = ["router"]
