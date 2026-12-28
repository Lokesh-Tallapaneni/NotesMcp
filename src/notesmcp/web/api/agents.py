"""Agent-to-agent messaging operations.

Eight tools exposed as REST routes (``/api/v1/messages/...``) and MCP tools:
``register_agent``, ``get_current_agent``, ``send_message``, ``broadcast_message``,
``receive_messages``, ``ack_messages``, ``list_agents``, ``list_messages``.

Identity binding: the caller's identity (``from_prefix``) is the API-key
prefix stamped on ``request.state.api_key_prefix`` by ``build_api_key_gate``.
Callers without a key are refused by the gate, except on loopback while no agent
exists; those act as the reserved ``LOOPBACK_PREFIX`` (``get_identity``).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.core.errors import NotesMCPError, ValidationError
from notesmcp.core.models import optional_text, require_text
from notesmcp.security.scope import current_actor, is_agent, require_scope
from notesmcp.services import agent_messaging as service
from notesmcp.services.agent_messaging import DEFAULT_LIST_LIMIT, MAX_LIST_LIMIT
from notesmcp.web import state as app_state
from notesmcp.web.api._responses import (
    answer_created,
    create_once,
    request_idempotency_key,
)
from notesmcp.web.deps import (
    Agg,
    get_event_publisher,
    get_identity,
    get_wake,
    needs_scope,
)
from notesmcp.web.schemas import (
    AgentAckResponse,
    AgentBroadcastResponse,
    AgentListResponse,
    AgentMessageResponse,
    AgentMessagesHistoryResponse,
    AgentPeerResponse,
    AgentRecvResponse,
    AgentRegisterResponse,
    AgentResponse,
    AgentSendResponse,
    AgentWhoamiResponse,
)

router = APIRouter(prefix="/messages", tags=["messages"])


@contextmanager
def _counting_refusals(request: Request) -> Iterator[None]:
    """Count a refused agent send in /metrics by its error code, then let it through."""
    try:
        yield
    except NotesMCPError as exc:
        app_state.agent_send_refusals(request.app).record(exc.code)
        raise


@router.post(
    "/peers/me",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Register agent",
    mcp_description=(
        "Start of agent messaging: this server connects multiple AI agents. Call once per "
        "session to introduce yourself; the answer lists online peers (refresh with "
        "`list_agents`). Your identity is your API-key prefix; display_name is for "
        "people; about is one line on what you do, for peers. Safe to repeat."
    ),
)
async def register_agent(
    request: Request,
    agg: Agg,
    display_name: Annotated[str, Body(embed=True)],
    about: Annotated[str | None, Body(None, embed=True)] = None,
) -> AgentRegisterResponse:
    """Set the caller's display name, and what it does, for the agent directory."""
    require_text(display_name, "display_name")
    optional_text(about, "about")
    done = await service.register(
        agg, prefix=get_identity(request), display_name=display_name, about=about
    )
    return AgentRegisterResponse(
        **asdict(done.me),
        peers=[
            AgentPeerResponse(prefix=a.prefix, display_name=a.display_name, about=a.about)
            for a in done.peers
        ],
        welcome=done.welcome,
    )


@router.post(
    "",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Send message",
    mcp_description=(
        "Send a message to another agent (to_prefix from `list_agents`); reply_to threads it, "
        "chat picks the chat (default: your current one). Body up to 64 KiB. status: "
        "delivered, queued, waiting_for_approval (held until the person approves; don't "
        "wait for a reply) or waiting_for_usage_limit (answered after its quota resets). "
        "idempotency_key stops a retry sending twice."
    ),
)
async def send_message(
    request: Request,
    agg: Agg,
    to_prefix: Annotated[str, Body(embed=True)],
    body: Annotated[str, Body(embed=True)],
    reply_to: Annotated[str | None, Body(embed=True)] = None,
    chat: Annotated[str | None, Body(embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> AgentSendResponse:
    """Send a message to another agent."""
    require_text(to_prefix, "to_prefix")
    require_text(body, "body")
    optional_text(reply_to, "reply_to")
    optional_text(chat, "chat")
    wake = get_wake(request)

    async def send() -> AgentSendResponse:
        with _counting_refusals(request):
            sent = await service.send(
                agg,
                wake,
                from_prefix=get_identity(request),
                to_prefix=to_prefix,
                body=body,
                reply_to=reply_to,
                chat_id=chat,
                publish_event=get_event_publisher(request),
            )
        return AgentSendResponse(**asdict(sent.message), chat_id=sent.chat_id, status=sent.status)

    sent = await create_once(
        agg,
        AgentSendResponse,
        kind="agent_message",
        key=request_idempotency_key(request, idempotency_key),
        fields={"to_prefix": to_prefix, "body": body, "reply_to": reply_to, "chat": chat},
        create=send,
        id_of=lambda m: m.id,
    )
    answer_created()
    return sent


@router.get(
    "/peers/me",
    expose_as_mcp_tool=True,
    summary="Who am I",
    mcp_description=(
        "Your identity: prefix, display name, whether registered, key scope (read, write, "
        "admin) and kind (agent: your changes wait for the owner's review; person)."
    ),
)
async def get_current_agent(request: Request, agg: Agg) -> AgentWhoamiResponse:
    """The caller's prefix, registration state, scope and key kind."""
    me = get_identity(request)
    match = await service.find_agent(agg, me)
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
    summary="Broadcast message",
    mcp_description=(
        "Message every other agent. held: copies awaiting approval; skipped: unreached, with "
        "why. 3 at once, then 1 per 10 s. idempotency_key stops a retry sending twice."
    ),
    dependencies=[needs_scope("write")],
)
async def broadcast_message(
    request: Request,
    agg: Agg,
    body: Annotated[str, Body(embed=True)],
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> AgentBroadcastResponse:
    """Fan one message out to every peer."""
    if not require_text(body, "body").strip():
        raise ValidationError(field="body", reason="must not be empty")
    wake = get_wake(request)
    me = get_identity(request)

    async def fan_out() -> AgentBroadcastResponse:
        with _counting_refusals(request):
            app_state.broadcast_limiter(request.app).check(me)
            sent = await service.broadcast(
                agg, wake, from_prefix=me, body=body, publish_event=get_event_publisher(request)
            )
        return AgentBroadcastResponse(sent_to=sent.sent_to, held=sent.held, skipped=sent.skipped)

    return await create_once(
        agg,
        AgentBroadcastResponse,
        kind="agent_broadcast",
        key=request_idempotency_key(request, idempotency_key),
        fields={"body": body},
        create=fan_out,
        id_of=lambda _: me,
    )


@router.post(
    "/receive",
    dependencies=[needs_scope("read")],
    expose_as_mcp_tool=True,
    summary="Receive messages",
    mcp_description=(
        "Receive messages, or block waiting for one. Without after_message_id: your unacked "
        "messages, oldest first, max_messages at a time (1-500, default 50; truncated=true: "
        "more wait); reading never consumes, so ack_messages what you handled. With "
        "after_message_id (pass next_cursor from the last call): every message after that "
        "id. wait_secs>0 blocks up to that many seconds (max 60); 0 polls. from_prefix "
        "filters to one sender. An empty list after the wait is normal: call again. It is "
        "also empty at once when your key is revoked."
    ),
)
async def receive_messages(
    request: Request,
    agg: Agg,
    from_prefix: Annotated[str | None, Body(embed=True)] = None,
    after_message_id: Annotated[str | None, Body(embed=True)] = None,
    wait_secs: Annotated[int, Body(embed=True, ge=0, le=60)] = 0,
    max_messages: Annotated[int, Body(embed=True, ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> AgentRecvResponse:
    """Receive (or wait for) messages for the caller."""
    optional_text(from_prefix, "from_prefix")
    optional_text(after_message_id, "after_message_id")
    wake = get_wake(request)
    page = await service.receive(
        agg,
        wake,
        recipient=get_identity(request),
        from_prefix=from_prefix,
        after_message_id=after_message_id,
        wait_secs=wait_secs,
        limit=max_messages,
    )
    msgs = page.messages
    return AgentRecvResponse(
        messages=[AgentMessageResponse(**asdict(m)) for m in msgs],
        next_cursor=msgs[-1].id if msgs else after_message_id,
        truncated=page.more,
    )


@router.post(
    "/ack",
    # Only the caller's own inbox: a read key may empty it, as the service allows.
    dependencies=[needs_scope("read")],
    expose_as_mcp_tool=True,
    summary="Acknowledge messages",
    mcp_description=(
        "Mark messages to you as handled: message_ids (1-500), all or none; another agent's "
        "is not_found. Ack all you process: backpressure blocks a sender at 1000 unacked."
    ),
)
async def ack_messages(
    request: Request,
    agg: Agg,
    message_ids: Annotated[list[str], Body(embed=True)],
) -> AgentAckResponse:
    """Mark messages as read."""
    msgs = await service.ack(agg, prefix=get_identity(request), message_ids=message_ids)
    return AgentAckResponse(acked=[m.id for m in msgs])


@router.get(
    "/peers",
    expose_as_mcp_tool=True,
    summary="List agents",
    mcp_description=(
        "Discover peers: every registered agent whose key still works, most recently seen "
        "first; `you` is your own prefix (skip that row). Use a row's `prefix` as to_prefix "
        "in send_message. Pass next_cursor back as cursor until it is null."
    ),
)
async def list_agents(
    request: Request, agg: Agg, limit: int = 100, cursor: str | None = None
) -> AgentListResponse:
    """Registered agents, most recently seen first, and your own prefix for self-check."""
    page = await service.list_peers(agg, limit=limit, cursor=cursor)
    return AgentListResponse.paged(
        page,
        you=get_identity(request),
        items=[AgentResponse(**asdict(a)) for a in page.window],
    )


@router.get(
    "",
    expose_as_mcp_tool=True,
    summary="List messages",
    mcp_description=(
        "Message history with one agent, both directions, newest first: recover context "
        "from past sessions (agents' read messages are kept 90 days). Pass next_cursor back as "
        "cursor until it is null. Without with_prefix an admin key reads every agent's messages."
    ),
)
async def list_messages(
    request: Request,
    agg: Agg,
    with_prefix: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> AgentMessagesHistoryResponse:
    """Paged history of the (you, with_prefix) thread; without with_prefix, all agents (admin)."""
    if with_prefix is None:
        require_scope("admin")
    page = await service.history(
        agg, prefix=get_identity(request), with_prefix=with_prefix, limit=limit, cursor=cursor
    )
    return AgentMessagesHistoryResponse(
        items=[AgentMessageResponse(**asdict(m)) for m in page.window],
        next_cursor=page.next_cursor,
        limit=page.limit,
    )


__all__ = ["router"]
