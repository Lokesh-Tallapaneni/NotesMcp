"""Agent chats, for a person's admin key (HTTP only, never MCP tools).

Agents talk through their own messaging tools; these routes are the person's side: posting,
approving what agents send each other, the queued strip, and the chat list and view. A key fenced
to some projects sees no chats (server-wide, like the agents themselves).
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated
from urllib.parse import quote

from veloce import APIRouter, Body, Query, Request, Response

from notesmcp.core.errors import ValidationError
from notesmcp.core.models import optional_text, require_text
from notesmcp.services import agent_chat_export as chat_export
from notesmcp.services import agent_chat_views as views
from notesmcp.services import agent_chats as service
from notesmcp.services.agent_chat_views import ChatSummary
from notesmcp.web import state as app_state
from notesmcp.web.api._responses import answer_created, create_once, request_idempotency_key
from notesmcp.web.deps import (
    Agg,
    Flag,
    get_cache_and_wake,
    get_event_publisher,
    get_identity,
    needs_person,
    needs_scope,
    read_flag,
)
from notesmcp.web.schemas import (
    AgentChatAskAnsweredResponse,
    AgentChatListResponse,
    AgentChatPostResponse,
    AgentChatResponse,
    AgentChatSearchHitResponse,
    AgentChatSearchResponse,
    AgentChatsResponse,
    AgentChatStepsResponse,
    AgentChatStoppedResponse,
    AgentChatViewResponse,
    AgentHeldMessageResponse,
    OkResponse,
)

router = APIRouter(prefix="/agent-chats", tags=["agents"])
ui_router = APIRouter(prefix="/agent-chats", tags=["agents"])

_PERSON = needs_person("use agent chats")


def _chat(summary: ChatSummary) -> AgentChatResponse:
    return AgentChatResponse.model_validate(asdict(summary))


@router.get("", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_list(
    request: Request, archived: Annotated[bool, Query()] = False
) -> AgentChatsResponse:
    """Every chat with the agents, newest activity first, then the older ones (or the archived)."""
    cache, _wake = get_cache_and_wake(request)
    if archived:
        chats = await views.list_archived(cache)
    else:
        found = await views.list_chats(cache, app_state.agent_supervisor(request.app))
        chats = [*found.recent, *found.older]
    return AgentChatsResponse(
        items=[_chat(c) for c in chats], next_cursor=None, limit=len(chats), total=len(chats)
    )


@router.post("", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_create(
    request: Request,
    name: Annotated[str, Body(embed=True)],
    members: Annotated[list[str], Body(embed=True)],
    mode: Annotated[str, Body("approve", embed=True)] = "approve",
) -> AgentChatResponse:
    """Start a group chat with some agents; it starts in Approve each unless told otherwise."""
    require_text(name, "name")
    cache, _wake = get_cache_and_wake(request)
    chat = await service.create_group(
        cache, name=name, members=members, mode=mode, publish_event=get_event_publisher(request)
    )
    answer_created()
    return _chat(await views.get_chat_summary(cache, chat.id))


@router.patch("/{chat_id}", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_update(
    request: Request,
    chat_id: str,
    name: Annotated[str | None, Body(None, embed=True)] = None,
    members: Annotated[list[str] | None, Body(None, embed=True)] = None,
    mode: Annotated[str | None, Body(None, embed=True)] = None,
    send_waiting: Annotated[Flag, Body(None, embed=True)] = None,
    archived: Annotated[Flag, Body(None, embed=True)] = None,
    paused: Annotated[Flag, Body(None, embed=True)] = None,
) -> AgentChatResponse:
    """Rename, change members, archive, switch Approve each and Auto, pause or resume."""
    cache, wake = get_cache_and_wake(request)
    publish = get_event_publisher(request)
    if name is not None or members is not None or archived is not None:
        await service.change_chat(
            cache, chat_id, name=name, members=members, archived=archived, publish_event=publish
        )
    if mode is not None:
        send = read_flag(send_waiting, "send_waiting", default=False)
        await service.set_mode(cache, wake, chat_id, mode, send_waiting=send, publish_event=publish)
    if paused is True:
        await service.pause(cache, chat_id, publish_event=publish)
    if paused is False:
        sup = app_state.agent_supervisor(request.app)
        await service.set_paused(cache, sup, chat_id, publish_event=publish)
    return _chat(await views.get_chat_summary(cache, chat_id))


@router.post("/{chat_id}/posts", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_post(
    request: Request,
    agg: Agg,
    chat_id: str,
    body: Annotated[str, Body(embed=True)],
    reply_to: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
    mentions: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> AgentChatPostResponse:
    """Post in a chat: to the agents you tag, the one you reply to, or everyone in it.

    ``mentions``: agent prefixes picked from the @ menu, added to the names typed in ``body``.
    """
    require_text(body, "body")
    optional_text(reply_to, "reply_to")
    cache, wake = get_cache_and_wake(request)

    async def post() -> AgentChatPostResponse:
        sent = await service.post_from_owner(
            cache,
            wake,
            owner_prefix=get_identity(request),
            chat_id=chat_id,
            body=body,
            reply_to=reply_to,
            publish_event=get_event_publisher(request),
            mentions=mentions,
        )
        view = await views.read_post(cache, sent.post_id)
        return AgentChatPostResponse.model_validate(asdict(view))

    posted = await create_once(
        agg,
        AgentChatPostResponse,
        kind="agent_chat_post",
        key=request_idempotency_key(request, idempotency_key),
        fields={"chat": chat_id, "body": body, "reply_to": reply_to, "mentions": mentions},
        create=post,
        id_of=lambda p: p.id,
    )
    answer_created()
    return posted


@router.post("/{chat_id}/send-now", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_send_now(request: Request, chat_id: str) -> AgentChatStoppedResponse:
    """Stop the answer being written in this chat so your queued messages go next (409 when
    no agent here is answering in this chat)."""
    cache, _wake = get_cache_and_wake(request)
    sup = app_state.agent_supervisor(request.app)
    return AgentChatStoppedResponse(stopped=await service.send_queued_now(cache, sup, chat_id))


@router.post("/{chat_id}/stop-answers", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_stop_answers(request: Request, chat_id: str) -> AgentChatStoppedResponse:
    """Stop every answer being written in this chat, keeping what each agent wrote (409 when
    none is)."""
    cache, _wake = get_cache_and_wake(request)
    sup = app_state.agent_supervisor(request.app)
    return AgentChatStoppedResponse(stopped=await service.stop_answers(cache, sup, chat_id))


@router.post("/{chat_id}/asks/{ask_id}", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_answer_ask(
    request: Request,
    chat_id: str,
    ask_id: str,
    allow: Annotated[Flag, Body(None, embed=True)] = None,
) -> AgentChatAskAnsweredResponse:
    """Allow or deny the tool call an agent in this chat waits on (permissions "Ask me"); 409
    when it no longer waits."""
    allowed = read_flag(allow, "allow")
    cache, _wake = get_cache_and_wake(request)
    sup = app_state.agent_supervisor(request.app)
    await service.answer_ask(cache, sup, chat_id, ask_id, allow=allowed)
    return AgentChatAskAnsweredResponse(allow=allowed)


@router.post("/{chat_id}/read", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_read(request: Request, chat_id: str) -> OkResponse:
    """You have seen this chat so far: its row stops showing as unread on every device."""
    cache, _wake = get_cache_and_wake(request)
    await service.mark_read(cache, chat_id, publish_event=get_event_publisher(request))
    return OkResponse()


@router.post("/messages/approve", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_approve(
    request: Request, ids: Annotated[list[str], Body(embed=True)]
) -> OkResponse:
    """Send agents' messages that wait for your approval."""
    if not ids:
        raise ValidationError(field="ids", reason="name at least one message")
    cache, wake = get_cache_and_wake(request)
    await service.approve(cache, wake, ids, publish_event=get_event_publisher(request))
    return OkResponse()


@router.post("/messages/{message_id}/send-edited", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_send_edited(
    request: Request, message_id: str, body: Annotated[str, Body(embed=True)]
) -> OkResponse:
    """Send a waiting message with your wording, marked as edited by you."""
    require_text(body, "body")
    cache, wake = get_cache_and_wake(request)
    await service.edit_and_send(
        cache, wake, message_id, body, publish_event=get_event_publisher(request)
    )
    return OkResponse()


@router.post("/messages/{message_id}/decline", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_decline(
    request: Request,
    message_id: str,
    reason: Annotated[str | None, Body(None, embed=True)] = None,
) -> OkResponse:
    """Don't send a waiting message; its agent gets a one-line notice, with ``reason`` if given."""
    optional_text(reason, "reason")
    cache, _wake = get_cache_and_wake(request)
    await service.decline(
        cache, message_id, reason=reason, publish_event=get_event_publisher(request)
    )
    return OkResponse()


@router.patch("/messages/{message_id}", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_edit_queued(
    request: Request, message_id: str, body: Annotated[str, Body(embed=True)]
) -> OkResponse:
    """Change your queued message before its agent starts on it (409 once it has)."""
    require_text(body, "body")
    cache, _wake = get_cache_and_wake(request)
    await service.edit_queued(cache, message_id, body, publish_event=get_event_publisher(request))
    return OkResponse()


@router.delete(
    "/messages/{message_id}", dependencies=[needs_scope("admin"), _PERSON], status_code=204
)
async def agent_chats_remove_queued(request: Request, message_id: str) -> None:
    """Take back your queued message before its agent starts on it (409 once it has)."""
    cache, _wake = get_cache_and_wake(request)
    await service.remove_queued(cache, message_id, publish_event=get_event_publisher(request))


@ui_router.get("/list", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_list_view(request: Request) -> AgentChatListResponse:
    """The Agents page's chat list: recent chats, then Older chats, then the archived ones."""
    cache, _wake = get_cache_and_wake(request)
    found = await views.list_chats(cache, app_state.agent_supervisor(request.app))
    return AgentChatListResponse(
        recent=[_chat(c) for c in found.recent],
        older=[_chat(c) for c in found.older],
        archived=[_chat(c) for c in found.archived],
        held=[AgentHeldMessageResponse(**asdict(h)) for h in found.held],
    )


@ui_router.get("/{chat_id}/view", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_view(
    request: Request,
    chat_id: str,
    before: Annotated[str | None, Query()] = None,
    through: Annotated[str | None, Query()] = None,
) -> AgentChatViewResponse:
    """One chat: a page of posts with statuses, your queued messages, approvals and progress.

    ``through`` names a post (a search hit): the view then reaches back to it.
    """
    cache, _wake = get_cache_and_wake(request)
    sup = app_state.agent_supervisor(request.app)
    view = await views.chat_view(cache, sup, chat_id, before=before, through=through)
    return AgentChatViewResponse.model_validate(asdict(view))


@ui_router.get("/search", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_search(
    request: Request,
    q: Annotated[str, Query()],
    chat_id: Annotated[str | None, Query()] = None,
) -> AgentChatSearchResponse:
    """Posts that contain ``q`` across every chat, or in ``chat_id`` alone, newest first."""
    cache, _wake = get_cache_and_wake(request)
    hits = await views.search_posts(cache, q, chat_id=chat_id)
    return AgentChatSearchResponse(items=[AgentChatSearchHitResponse(**asdict(h)) for h in hits])


@ui_router.get("/{chat_id}/export", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_export(request: Request, agg: Agg, chat_id: str) -> Response:
    """The whole chat as one Markdown download, oldest first (a page link, not an MCP tool)."""
    cache, _wake = get_cache_and_wake(request)
    exported = await chat_export.export_chat(cache, chat_id, local_day=agg.local_day)
    return Response(
        body=exported.text.encode("utf-8"),
        content_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(exported.filename)}",
            "X-Content-Type-Options": "nosniff",
            # Not kept by the browser cache: the chat must not outlive a sign-out.
            "Cache-Control": "private, no-store",
        },
    )


@ui_router.get("/posts/{post_id}/steps", dependencies=[needs_scope("admin"), _PERSON])
async def agent_chats_post_steps(request: Request, post_id: str) -> AgentChatStepsResponse:
    """The steps an agent took to write one answer, opened from its "n steps" line."""
    cache, _wake = get_cache_and_wake(request)
    steps = await views.post_steps(cache, post_id)
    return AgentChatStepsResponse.model_validate({"items": steps})


routers = (router,)
ui_routers = (ui_router,)
