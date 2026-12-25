"""Agent chats from the owner's side: posting in a chat, where tags and replies pick who reads."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from notesmcp.agent_sessions.managed import STOPPED_BY_YOU
from notesmcp.agents import chat_routing, messaging
from notesmcp.core.errors import ConflictError, NotFoundError, ValidationError
from notesmcp.services.agent_sessions import STATE_TEXT, resume_chat

if TYPE_CHECKING:
    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache import StoredChat, StoredChatMessage, StoredManagedAgent, StoredTurn
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

CHAT_MODES: Final = frozenset({"approve", "auto"})
DIRECT_PREFIX: Final = "direct:"
MAX_GROUP_NAME: Final = 80
# A conversation named from its first message keeps a title short enough for one row.
NAME_FROM_MESSAGE: Final = 60
NEW_CONVERSATION: Final = "New conversation"
DECLINED_NOTICE: Final = "The person did not send your message to {name}."
DECLINED_WITH_REASON: Final = "The person did not send your message to {name}: {reason}"
DECLINE_REASON_MAX: Final = 500
PAUSED_REASON: Final = "Paused after replies in a row"
PAUSED_BY_YOU_REASON: Final = "Paused by you"
# States in which a managed agent does not answer now, whatever the message's turn.
_AGENT_NOT_ANSWERING: Final = frozenset({"stopped", "failed", "limited"})
_TURN_FAILED: Final = frozenset({"failed", "timed_out"})


@dataclass(frozen=True, slots=True)
class StatusView:
    """What the person sees under a message to an agent; ``reason`` explains a wait or failure."""

    kind: str
    reason: str | None


async def member_names(cache: UnifiedCache, chat_id: str) -> dict[str, str]:
    """Each agent in the chat, prefix to display name (the prefix when it never registered)."""
    return (await member_names_of_chats(cache, [chat_id]))[chat_id]


async def member_names_of_chats(
    cache: UnifiedCache, chat_ids: Sequence[str]
) -> dict[str, dict[str, str]]:
    """:func:`member_names` for many chats, in two reads."""
    members = await cache.agents.list_members_of_chats(chat_ids)
    prefixes = sorted({p for listed in members.values() for p in listed})
    registered = await cache.agents.list_agent_names(prefixes)
    return {c: {p: registered.get(p, p) for p in listed} for c, listed in members.items()}


async def post_from_owner(
    cache: UnifiedCache,
    wake: WakeRegistry,
    *,
    owner_prefix: str,
    chat_id: str,
    body: str,
    reply_to: str | None,
    publish_event: messaging.EventPublisher | None = None,
    mentions: Sequence[str] | None = None,
) -> messaging.SentPost:
    """Post the owner's ``body`` in a chat: to the tagged agents, the replied-to agent, or all.

    ``mentions`` are agents picked from the @ menu, by prefix: they count however the text now
    names them (a rename since would otherwise send the message to everyone), together with
    tags typed by hand. The owner's posts are never held, and posting lifts the chat's loop pause.
    """
    chat = await _chat_to_post_in(cache, chat_id)
    names = await member_names(cache, chat_id)
    tagged = await _tagged(cache, body, names, picked=mentions or ())
    reply_author = await _reply_author(cache, chat_id, reply_to)
    # An untagged message skips agents whose key was revoked; a tag names one on purpose.
    reachable = list(names)
    if not isinstance(tagged, list):
        reachable = [p for p in names if not await messaging.is_key_dead(cache, p)]
    recipients = chat_routing.resolve_recipients(
        reachable, mentions=tagged, reply_to_author=reply_author
    )
    if not recipients:
        raise ValidationError(
            field="body", reason="nobody in this conversation can read that message"
        )
    async with cache.transaction():
        sent = await messaging.send_post(
            cache,
            wake,
            from_prefix=owner_prefix,
            to_prefixes=recipients,
            body=body,
            reply_to=reply_to,
            chat_id=chat_id,
            mentions=tagged,
            publish_event=publish_event,
        )
        if chat.name is None and _named_by_first_message(chat):
            await cache.agents.update_chat(chat_id, name=name_from_message(body))
        # Writing in a chat the reply limit paused lets it run again; a pause by you stays.
        if chat.reply_count or chat.paused_at:
            paused_by_you = await cache.agents.is_chat_paused_by_you(chat_id)
            await cache.agents.update_chat(
                chat_id, reply_count=0, paused_at=chat.paused_at if paused_by_you else None
            )
    return sent


async def start_recipients(
    cache: UnifiedCache, sup: Supervisor | None, sent: messaging.SentPost
) -> list[str]:
    """Start the stopped agents the person's ``sent`` message went to; their names.

    Writing to an agent you stopped is asking it to answer, so it starts as Start would. Only
    the person's posts do this: an agent's message to a stopped agent waits until you start it.
    """
    if sup is None:
        return []
    to = {m.to_prefix for m in sent.messages}
    started: list[str] = []
    for row in await cache.agents.list_managed_agents():
        if row.key_prefix in to and not row.enabled:
            await sup.start_agent(row.id)
            started.append(row.name)
    if started:
        logger.info("agents_started_by_message", extra={"chat_id": sent.chat_id, "agents": started})
    return started


async def _tagged(
    cache: UnifiedCache, body: str, names: dict[str, str], *, picked: Sequence[str]
) -> chat_routing.Mentions:
    """The agents ``body`` tags by name, with those picked from the @ menu; @all wins."""
    for prefix in picked:
        if prefix not in names:
            name = (await cache.agents.list_agent_names([prefix])).get(prefix, prefix)
            raise ValidationError(field="mentions", reason=f"{name} is not in this conversation.")
    typed = chat_routing.parse_mentions(body, names)
    if typed == "all" or not picked:
        return typed
    return list(dict.fromkeys([*(typed or []), *picked]))


async def _chat_to_post_in(cache: UnifiedCache, chat_id: str) -> StoredChat:
    """The chat, or an agent's direct chat opened by the person's first message to it."""
    chat = await cache.agents.get_chat(chat_id)
    if chat is not None and chat.archived_at is not None:
        raise ConflictError(
            "this conversation is archived; restore it to post", details={"chat": chat_id}
        )
    if chat is not None:
        return chat
    prefix = await unstarted_direct_agent(cache, chat_id)
    if prefix is not None:
        return await cache.agents.ensure_direct_chat(prefix, now=cache.agents.clock().isoformat())
    raise NotFoundError(f"conversation not found: {chat_id}")


async def unstarted_direct_agent(cache: UnifiedCache, chat_id: str) -> str | None:
    """The agent of a direct chat nothing was said in yet, or None."""
    prefix = chat_id.removeprefix(DIRECT_PREFIX)
    if not chat_id.startswith(DIRECT_PREFIX) or not await _is_agent(cache, prefix):
        return None
    return prefix


async def _is_agent(cache: UnifiedCache, prefix: str) -> bool:
    if await cache.agents.get_agent(prefix) is None:
        return False
    return not await chat_routing.is_owner(cache, prefix)


async def check_members(cache: UnifiedCache, members: list[str]) -> list[str]:
    unique = list(dict.fromkeys(members))
    if not unique:
        raise ValidationError(field="members", reason="a group needs at least one agent")
    for prefix in unique:
        if not await _is_agent(cache, prefix):
            raise ValidationError(field="members", reason=f"no agent {prefix!r}")
        if await messaging.is_key_dead(cache, prefix):
            agent = await cache.agents.get_agent(prefix)
            name = str(agent["display_name"]) if agent else prefix
            raise ValidationError(
                field="members", reason=f"{name} was removed and can no longer get messages"
            )
    return unique


def check_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned or len(cleaned) > MAX_GROUP_NAME:
        raise ValidationError(
            field="name", reason=f"a group name is 1 to {MAX_GROUP_NAME} characters"
        )
    return cleaned


async def create_group(
    cache: UnifiedCache,
    *,
    name: str,
    members: list[str],
    mode: str = "approve",
    publish_event: messaging.EventPublisher | None = None,
) -> StoredChat:
    """A group the person makes of some agents, and its first conversation (which it answers);
    it starts in Approve each unless told."""
    if mode not in CHAT_MODES:
        raise ValidationError(field="mode", reason="mode is approve or auto")
    cleaned = check_name(name)
    now = cache.agents.clock().isoformat()
    async with cache.transaction():
        group = await cache.agents.create_agent_group(
            cleaned, await check_members(cache, members), mode=mode, now=now
        )
        chat = await cache.agents.create_group_conversation(group.id, title=cleaned, now=now)
        if chat is None:
            raise NotFoundError(f"agent group not found: {group.id}")
        await messaging.announce_chat(cache, publish_event, chat_id=chat.id, change="created")
    return chat


class ChatRef(Protocol):
    """What naming a conversation needs of a chat: its id and kind."""

    @property
    def id(self) -> str: ...

    @property
    def kind(self) -> str: ...


def is_later_direct(chat: ChatRef) -> bool:
    """An agent's conversation after its first: its id has a part of its own."""
    return chat.kind == "direct" and chat.id.count(":") > 1


def _named_by_first_message(chat: StoredChat) -> bool:
    """A conversation started without a title (a later direct one, or a group's)."""
    return chat.kind == "group" or is_later_direct(chat)


def name_from_message(body: str) -> str:
    """A conversation's name from its first message: the first line, cut to fit a name."""
    line = next((ln for ln in body.splitlines() if ln.strip()), "")
    # An @[Name](person:id) or @Name tag reads as the name alone.
    line = re.sub(r"@\[([^\]]+)\]\([^)]*\)", r"\1", line)
    line = " ".join(line.split()) or NEW_CONVERSATION
    return line if len(line) <= NAME_FROM_MESSAGE else line[: NAME_FROM_MESSAGE - 1] + "…"


async def change_chat(
    cache: UnifiedCache,
    chat_id: str,
    *,
    name: str | None = None,
    members: list[str] | None = None,
    archived: bool | None = None,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Archive or restore any chat; rename a conversation; change who is in a group (every
    conversation of the group follows)."""
    async with cache.transaction():
        chat = await cache.agents.get_chat(chat_id)
        if chat is None:
            raise NotFoundError(f"conversation not found: {chat_id}")
        if chat.kind == "pair" and name is not None:
            raise ValidationError(
                field="name", reason="a conversation between two agents has no name"
            )
        group_id = await cache.agents.get_chat_group(chat_id)
        if members is not None and group_id is None:
            raise ValidationError(field="members", reason="only a group changes members")
        fields: dict[str, object] = {}
        if name is not None:
            fields["name"] = check_name(name)
        if archived is not None:
            fields["archived_at"] = cache.agents.clock().isoformat() if archived else None
        if fields:
            await cache.agents.update_chat(chat_id, **fields)
        changed = [chat_id]
        if members is not None and group_id is not None:
            checked = await check_members(cache, members)
            await cache.agents.update_agent_group(group_id, members=checked)
            changed = await cache.agents.list_group_chat_ids(group_id)
        for each in changed:
            await messaging.announce_chat(cache, publish_event, chat_id=each, change="details")


async def update_chat(
    cache: UnifiedCache,
    wake: WakeRegistry,
    sup: Supervisor | None,
    chat_id: str,
    *,
    name: str | None = None,
    members: list[str] | None = None,
    archived: bool | None = None,
    mode: str | None = None,
    send_waiting: bool = False,
    paused: bool | None = None,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Apply one edit of a chat: every change lands or, if any is refused, none does.

    A resume through the running supervisor wakes agents at once, so it runs after the rest
    has committed.
    """
    async with cache.transaction():
        if name is not None or members is not None or archived is not None:
            await change_chat(
                cache,
                chat_id,
                name=name,
                members=members,
                archived=archived,
                publish_event=publish_event,
            )
        if mode is not None:
            await set_mode(
                cache, wake, chat_id, mode, send_waiting=send_waiting, publish_event=publish_event
            )
        if paused is True:
            await pause(cache, chat_id, publish_event=publish_event)
        if paused is False and sup is None:
            await set_paused(cache, None, chat_id, publish_event=publish_event)
    if paused is False and sup is not None:
        await set_paused(cache, sup, chat_id, publish_event=publish_event)


async def mark_read(
    cache: UnifiedCache, chat_id: str, *, publish_event: messaging.EventPublisher | None = None
) -> None:
    """The person has seen everything in ``chat_id`` so far; their other devices drop the mark."""
    async with cache.transaction():
        if await cache.agents.get_chat(chat_id) is None:
            raise NotFoundError(f"conversation not found: {chat_id}")
        await cache.agents.mark_chat_seen(chat_id)
        await messaging.announce_chat(cache, publish_event, chat_id=chat_id, change="read")


async def _reply_author(cache: UnifiedCache, chat_id: str, reply_to: str | None) -> str | None:
    if reply_to is None:
        return None
    replied = await cache.agents.get_chat_message(reply_to)
    if replied is None or replied.chat_id != chat_id:
        raise NotFoundError(f"message not found in this conversation: {reply_to}")
    return replied.from_prefix


async def approve(
    cache: UnifiedCache,
    wake: WakeRegistry,
    message_ids: list[str],
    *,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Send messages that wait for the person's approval, waking their recipients."""
    async with cache.transaction():
        rows = [await _held_row(cache, message_id) for message_id in message_ids]
        await cache.agents.set_held(message_ids, None)
        for row in rows:
            await _deliver(cache, wake, row, publish_event)
        for chat_id in dict.fromkeys(row.chat_id for row in rows):
            await messaging.announce_chat(cache, publish_event, chat_id=chat_id, change="held")


async def edit_and_send(
    cache: UnifiedCache,
    wake: WakeRegistry,
    message_id: str,
    body: str,
    *,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Send a waiting message with the person's wording instead of the agent's."""
    messaging.check_body(body)
    async with cache.transaction():
        row = await _held_row(cache, message_id)
        await cache.agents.set_held([message_id], None, body=body, edited_by="person")
        await _deliver(cache, wake, row, publish_event)
        await messaging.announce_chat(cache, publish_event, chat_id=row.chat_id, change="held")


async def decline(
    cache: UnifiedCache,
    message_id: str,
    *,
    reason: str | None = None,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Keep a waiting message from its recipient and tell the sending agent why, without waking."""
    why = (reason or "").strip()
    if len(why) > DECLINE_REASON_MAX:
        raise ValidationError(field="reason", reason=f"at most {DECLINE_REASON_MAX} characters")
    async with cache.transaction():
        row = await _held_row(cache, message_id)
        await cache.agents.set_held([message_id], "declined")
        names = await member_names(cache, row.chat_id)
        name = names.get(row.to_prefix, row.to_prefix)
        await messaging.post_notice(
            cache,
            publish_event,
            chat_id=row.chat_id,
            to_prefix=row.from_prefix,
            body=DECLINED_WITH_REASON.format(name=name, reason=why)
            if why
            else DECLINED_NOTICE.format(name=name),
            reply_to=row.id,
            change="held",
        )


async def pause(
    cache: UnifiedCache,
    chat_id: str,
    *,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Pause a chat between agents: none of its agents takes a message in it until you resume.

    An answer already being written finishes; Stop this answer ends it.
    """
    chat = await cache.agents.get_chat(chat_id)
    if chat is None:
        raise NotFoundError(f"conversation not found: {chat_id}")
    if chat.kind == "direct":
        raise ValidationError(
            field="paused",
            reason="a conversation with one agent has nothing to pause; stop the agent",
        )
    async with cache.transaction():
        await cache.agents.set_chat_paused_by_you(chat_id, now=cache.agents.clock().isoformat())
        await messaging.announce_chat(cache, publish_event, chat_id=chat_id, change="status")


async def set_paused(
    cache: UnifiedCache,
    sup: Supervisor | None,
    chat_id: str,
    *,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Let a paused chat run again (Resume in its header), whatever paused it."""
    if await cache.agents.get_chat(chat_id) is None:
        raise NotFoundError(f"conversation not found: {chat_id}")
    await resume_chat(cache, sup, chat_id, publish_event=publish_event)


async def _answering_here(
    cache: UnifiedCache, sup: Supervisor | None, chat_id: str
) -> tuple[Supervisor, list[tuple[StoredManagedAgent, str]]]:
    """The running supervisor and the agents writing an answer in ``chat_id`` now, each with
    that turn's id; one answering in another chat is not listed."""
    if await cache.agents.get_chat(chat_id) is None:
        raise NotFoundError(f"conversation not found: {chat_id}")
    if sup is None:
        raise ConflictError("agents run only in the web server (notesmcp --web)")
    agents = {a.key_prefix: a for a in await cache.agents.list_managed_agents()}
    answering: list[tuple[StoredManagedAgent, str]] = []
    for m in await cache.agents.list_chat_members(chat_id):
        turn = await cache.agents.get_current_turn(m.prefix) if m.prefix in agents else None
        if turn is not None and turn[1] == chat_id:
            answering.append((agents[m.prefix], turn[0]))
    return sup, answering


async def answer_ask(
    cache: UnifiedCache, sup: Supervisor | None, chat_id: str, ask_id: str, *, allow: bool
) -> None:
    """Allow or deny the tool call an agent waits on in this chat (permissions "Ask me")."""
    if await cache.agents.get_chat(chat_id) is None:
        raise NotFoundError(f"conversation not found: {chat_id}")
    if sup is None or not sup.answer_ask(chat_id, ask_id, allow=allow):
        raise ConflictError("It is no longer waiting: it was answered, stopped or timed out.")


async def stop_answers(cache: UnifiedCache, sup: Supervisor | None, chat_id: str) -> list[str]:
    """Stop all: stop every answer being written in this chat, keeping what each wrote.

    Returns the names of the agents stopped; an agent answering in another chat goes on.
    """
    running, stopping = await _answering_here(cache, sup, chat_id)
    if not stopping:
        raise ConflictError("Nothing to stop: no agent is answering in this conversation")
    # Each stop names its turn: an agent that finished here meanwhile and began another chat's
    # answer goes on.
    await asyncio.gather(*(running.stop_answer(a.id, turn) for a, turn in stopping))
    return [a.name for a, _turn in stopping]


async def send_queued_now(cache: UnifiedCache, sup: Supervisor | None, chat_id: str) -> list[str]:
    """Stop and send now: stop each answer being written in this chat that has your messages
    queued behind it, so they are the agent's next turn. Returns the names of the agents stopped.

    An agent answering in another chat is left alone; your message waits for it there.
    """
    running, answering = await _answering_here(cache, sup, chat_id)
    stopping = []
    for agent, turn in answering:
        senders = await cache.agents.list_queued_senders(chat_id, to_prefix=agent.key_prefix)
        # The person writes from this computer or with a person key; either is theirs.
        if await chat_routing.owners_among(cache, senders):
            stopping.append((agent, turn))
    if not stopping:
        raise ConflictError("Nothing to send now: no agent here is answering in this conversation")
    await asyncio.gather(*(running.stop_answer(a.id, turn) for a, turn in stopping))
    return [a.name for a, _turn in stopping]


async def set_mode(
    cache: UnifiedCache,
    wake: WakeRegistry,
    chat_id: str,
    mode: str,
    *,
    send_waiting: bool,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Switch a chat between Approve each and Auto; Auto can also send what is waiting."""
    if mode not in CHAT_MODES:
        raise ValidationError(field="mode", reason="mode is approve or auto")
    if chat_id.startswith(DIRECT_PREFIX):
        raise ValidationError(field="mode", reason="a conversation with one agent has no approvals")
    async with cache.transaction():
        if await cache.agents.get_chat(chat_id) is None:
            raise NotFoundError(f"conversation not found: {chat_id}")
        await cache.agents.update_chat(chat_id, mode=mode)
        if mode == "auto" and send_waiting:
            waiting = await cache.agents.list_held(chat_id)
            await cache.agents.set_held([row.id for row in waiting], None)
            for row in waiting:
                await _deliver(cache, wake, row, publish_event)
        await messaging.announce_chat(cache, publish_event, chat_id=chat_id, change="mode")


async def edit_queued(
    cache: UnifiedCache,
    message_id: str,
    body: str,
    *,
    publish_event: messaging.EventPublisher | None = None,
) -> None:
    """Change the person's message before its agents start on it (409 once any has).

    A message to several agents changes for all of them or for none.
    """
    messaging.check_body(body)
    async with cache.transaction():
        row = await _own_queued_row(cache, message_id)
        for copy in await _copies(cache, row):
            if not await cache.agents.update_unread_body(copy, body):
                raise _already_started(message_id)
        await messaging.announce_chat(cache, publish_event, chat_id=row.chat_id, change="post")


async def remove_queued(
    cache: UnifiedCache, message_id: str, *, publish_event: messaging.EventPublisher | None = None
) -> None:
    """Take back the person's message before its agents start on it (409 once any has).

    A message to several agents is taken back from all of them or from none.
    """
    async with cache.transaction():
        row = await _own_queued_row(cache, message_id)
        for copy in await _copies(cache, row):
            if not await cache.agents.delete_unread_message(copy):
                raise _already_started(message_id)
        await messaging.announce_chat(cache, publish_event, chat_id=row.chat_id, change="post")


def message_status(
    row: StoredChatMessage,
    *,
    turn: StoredTurn | None,
    agent_state: str | None,
    chat_paused: bool,
    replied: bool,
    paused_by_you: bool = False,
) -> StatusView:
    """The status of a message to an agent (design §7.2).

    ``turn`` is the latest turn that took the message, ``agent_state`` the recipient's managed
    state (None for an agent run outside this server), ``replied`` whether its recipient has
    answered it since.
    """
    if row.held == "approval":
        return StatusView("waiting_for_approval", None)
    if row.held == "declined":
        return StatusView("not_sent", None)
    if turn is not None:
        if turn.outcome == "working":
            return StatusView("read", None)
        if turn.outcome == "done":
            return StatusView("answered" if turn.reply_message_id else "read", None)
        # Unread after a failed turn means another attempt is coming.
        if turn.outcome in _TURN_FAILED and row.acked_at is not None:
            # Stopping is the person's choice, not a failure.
            if turn.error == STOPPED_BY_YOU:
                return StatusView("stopped", None)
            return StatusView("failed", turn.error)
    elif row.acked_at is not None or row.delivered_at is not None:
        return StatusView("answered" if replied else "read", None)
    if agent_state in _AGENT_NOT_ANSWERING:
        return StatusView("waiting", STATE_TEXT[agent_state])
    if chat_paused:
        return StatusView("waiting", PAUSED_BY_YOU_REASON if paused_by_you else PAUSED_REASON)
    if agent_state == "working" and turn is None:
        return StatusView("queued", None)
    return StatusView("sent", None)


async def _held_row(cache: UnifiedCache, message_id: str) -> StoredChatMessage:
    row = await cache.agents.get_chat_message(message_id)
    if row is None:
        raise NotFoundError(f"message not found: {message_id}")
    if row.held != "approval":
        raise ConflictError(
            "that message is no longer waiting for approval", details={"message_id": message_id}
        )
    return row


async def _deliver(
    cache: UnifiedCache,
    wake: WakeRegistry,
    row: StoredChatMessage,
    publish_event: messaging.EventPublisher | None,
) -> None:
    await messaging.announce_delivery(
        cache,
        wake,
        publish_event,
        message_id=row.id,
        from_prefix=row.from_prefix,
        to_prefix=row.to_prefix,
    )


async def _own_queued_row(cache: UnifiedCache, message_id: str) -> StoredChatMessage:
    row = await cache.agents.get_chat_message(message_id)
    if row is None:
        raise _already_started(message_id)
    if not await chat_routing.is_owner(cache, row.from_prefix):
        raise ConflictError(
            "only your own messages can be changed", details={"message_id": message_id}
        )
    return row


async def _copies(cache: UnifiedCache, row: StoredChatMessage) -> list[str]:
    """The inbox rows of ``row``'s post: one per agent it went to."""
    post = await cache.agents.get_post(row.post_id)
    return [m.id for m in post.messages] if post is not None else [row.id]


def _already_started(message_id: str) -> ConflictError:
    return ConflictError(
        "the agent already started on that message", details={"message_id": message_id}
    )


__all__ = [
    "CHAT_MODES",
    "DECLINED_NOTICE",
    "DIRECT_PREFIX",
    "NEW_CONVERSATION",
    "ChatRef",
    "StatusView",
    "approve",
    "change_chat",
    "create_group",
    "decline",
    "edit_and_send",
    "edit_queued",
    "is_later_direct",
    "mark_read",
    "member_names",
    "member_names_of_chats",
    "message_status",
    "post_from_owner",
    "remove_queued",
    "set_mode",
    "set_paused",
    "unstarted_direct_agent",
]
