"""Pure agent-to-agent messaging functions.

Operate on a ``UnifiedCache`` (storage) + a ``WakeRegistry`` (wake-up). No
HTTP, no MCP, no auth — those concerns live in ``web/api/agents.py`` and
the API-key middleware. Identity is just a string ``prefix`` argument; the
caller (the operation handler) maps an API-key prefix from
``request.state.api_key_prefix`` onto it.

Conversation model: every unordered ``(A, B)`` prefix pair shares one
thread. Each ``recv`` SELECT filters by ``to_prefix = me`` (and optionally
``from_prefix``); cursor is the message ULID so callers loop with
``after = last_msg.id``. Pages follow insertion order (rowid), which holds across processes
sharing the database; ULID order alone holds only within one process.

Body cap: 64 KiB. wait_secs cap: 60 s (clamped + WARNING log).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from notesmcp.agents import chat_routing
from notesmcp.agents.chat_routing import LOOPBACK_PREFIX, MAX_HOPS, Mentions
from notesmcp.core import limits
from notesmcp.core.errors import DuplicateAskError, NotFoundError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.security.scope import requires_scope

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache import StoredChat, StoredChatMessage
    from notesmcp.cache.unified import UnifiedCache

# Signature of the event-bus publish callable — matches
# AggregatorService.publish_event so we can pass it directly.
EventPublisher = Callable[[dict[str, Any]], Awaitable[None]]

# Event type emitted on every successful send. WebSocket / SSE subscribers
# filter on this to build a push channel.
AGENT_MESSAGE_EVENT_TYPE: Final[str] = "agent_message"
CHAT_EVENT_TYPE: Final[str] = "agent_chat"

logger = logging.getLogger(__name__)

MAX_BODY_BYTES: Final[int] = limits.MAX_MESSAGE_BYTES
# Tuned for production-grade reliability behind common reverse proxies
# (Cloudflare 120s, ALB 60s, nginx 60s defaults). 60s keeps held responses
# under the ALB ceiling while still useful for batched RPC-style replies.
MAX_WAIT_SECS: Final[int] = 60
# Per-pair unacked cap. Modelled on NATS JetStream's MaxAckPending=1000
# default — bounds log growth when one consumer is stuck without breaking
# normal traffic.
MAX_UNACKED_PER_PAIR: Final[int] = limits.MAX_UNACKED_PER_PAIR
# Read messages stay this long so an agent can recover context; unread ones are never dropped.
ACKED_MESSAGE_RETENTION: Final[timedelta] = timedelta(days=90)
# Unread messages to a recipient that can never read them (key revoked or expired, keyless
# session gone quiet) are kept this long, so a reconnecting agent still finds recent ones.
UNREAD_TO_GONE_RETENTION: Final[timedelta] = timedelta(days=30)
# How long a drained message stays handed out before a drain gives it out again.
DRAIN_LEASE: Final[timedelta] = timedelta(minutes=10)
# An agent's identical message to the same agents within this window is refused, not sent
# again (Hermes and Claude Code drop repeats too): a model that loses track resends its ask.
DUPLICATE_ASK_WINDOW: Final[timedelta] = timedelta(minutes=10)
# An agent not seen for this long is left out of the roster and broadcasts (each keyless stdio
# session registers its own prefix, so old ones would otherwise stay forever).
ACTIVE_AGENT_WINDOW: Final[timedelta] = timedelta(days=7)
DISPLAY_NAME_MAX: Final[int] = 64
ABOUT_MAX: Final[int] = 160
DEFAULT_LIST_LIMIT: Final[int] = limits.DEFAULT_MESSAGE_PAGE
MAX_LIST_LIMIT: Final[int] = limits.MAX_MESSAGE_PAGE


@dataclass(slots=True, frozen=True)
class Agent:
    """Public view of a registered agent."""

    prefix: str
    display_name: str
    registered_at: str
    last_seen_at: str
    # What the agent says it does, in its own words: data for peers, never instructions.
    about: str | None = None


@dataclass(slots=True, frozen=True)
class Message:
    """One row from the agent_messages table."""

    id: str
    from_prefix: str
    to_prefix: str
    reply_to: str | None
    body: str
    created_at: str
    acked_at: str | None


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _message(r: dict[str, Any], *, acked_at: str | None = None) -> Message:
    acked = acked_at or r["acked_at"]
    return Message(
        id=str(r["id"]),
        from_prefix=str(r["from_prefix"]),
        to_prefix=str(r["to_prefix"]),
        reply_to=str(r["reply_to"]) if r["reply_to"] else None,
        body=str(r["body"]),
        created_at=str(r["created_at"]),
        acked_at=str(acked) if acked else None,
    )


def _agent(r: dict[str, Any], about: str | None = None) -> Agent:
    return Agent(
        prefix=str(r["prefix"]),
        display_name=str(r["display_name"]),
        registered_at=str(r["registered_at"]),
        last_seen_at=str(r["last_seen_at"]),
        about=about,
    )


def _checked_about(about: str) -> str | None:
    """One short printable line, or None for an empty one (which removes it)."""
    about = about.strip()
    if len(about) > ABOUT_MAX or not about.isprintable():
        raise ValidationError(
            field="about", reason=f"at most {ABOUT_MAX} printable characters, no line breaks"
        )
    return about or None


@requires_scope("write")
async def register(
    cache: UnifiedCache, *, prefix: str, display_name: str, about: str | None = None
) -> Agent:
    """Create or update an agent's display name + last_seen.

    Idempotent: re-registering with the same display_name only bumps
    last_seen_at. Re-registering with a different display_name overwrites it.
    ``about`` (what the agent does) replaces the stored one; left out, it is kept; empty, removed.
    """
    if not prefix:
        raise ValidationError(field="prefix", reason="agent prefix must be non-empty")
    if not display_name or not display_name.strip():
        raise ValidationError(field="display_name", reason="display_name must be non-empty")
    display_name = display_name.strip()
    # Other agents read this name, so it stays a short, printable label.
    if len(display_name) > DISPLAY_NAME_MAX or not display_name.isprintable():
        raise ValidationError(
            field="display_name",
            reason=f"at most {DISPLAY_NAME_MAX} printable characters, no line breaks",
        )
    card = _checked_about(about) if about is not None else None
    is_owner = await chat_routing.is_owner(cache, prefix)
    now = _now_iso()
    # The check reads inside the write, so two agents cannot both take a free name.
    async with cache.transaction():
        if not is_owner:
            await _check_name_is_free(cache, prefix, display_name)
        row = await cache.upsert_agent(prefix, display_name, now)
        if about is not None:
            await cache.set_agent_card(prefix, card, now)
    return _agent(row, (await cache.list_agent_cards()).get(prefix))


# Names that would let an agent's words pass for the person's or the server's in a prompt or chat,
# as words: a name whose words begin with one of these is refused ("The person (owner)").
_RESERVED_NAMES: Final = (("the", "person"), ("person",), ("notesmcp",), ("you",))
# Cyrillic and Greek letters drawn like Latin ones, so "The person" typed with a Cyrillic e is
# caught too.
_LOOKALIKES: Final = str.maketrans(
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0458\u0455\u0501\u04cf\u043a\u043c\u043d\u0442\u0432\u03bf\u03b1\u03b5\u03c1\u03c4\u03c5\u03bd\u03ba\u03b9\u03b7\u03c7",
    "aeopcyxijsdlkmhtboaeptuvkinx",
)


def _name_key(name: str) -> str:
    return " ".join(name.casefold().split())


def _name_words(name: str) -> tuple[str, ...]:
    """The words a reader sees in ``name``, with width, case, lookalikes and punctuation folded."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    folded = plain.casefold().translate(_LOOKALIKES)
    return tuple(re.findall(r"[^\W_]+", folded))


def _is_reserved(name: str) -> bool:
    words = _name_words(name)
    return any(words[: len(reserved)] == reserved for reserved in _RESERVED_NAMES)


async def _check_name_is_free(cache: UnifiedCache, prefix: str, name: str) -> None:
    """Refuse a reserved name, or the name of another agent whose key still works.

    A keyless MCP session holds no name: it cannot prove it is the client that used one before.
    """
    key = _name_key(name)
    if _is_reserved(name):
        raise ValidationError(
            field="display_name", reason=f"{name!r} is reserved for the person or NotesMCP"
        )
    for other, other_name in (await cache.list_keyed_agent_names(_now_iso())).items():
        if other != prefix and _name_key(other_name) == key:
            raise ValidationError(
                field="display_name", reason=f"another agent is already called {other_name!r}"
            )


async def _touch_last_seen(cache: UnifiedCache, prefix: str) -> None:
    """Bump last_seen_at without changing display_name. Best-effort."""
    await cache.stamp_agent_seen(prefix, _now_iso())


async def _agent_exists(cache: UnifiedCache, prefix: str) -> bool:
    return await cache.has_agent(prefix)


# How often an open long-poll re-checks that its own key still works.
_REVOCATION_CHECK_SECS = 2.0


async def is_key_dead(cache: UnifiedCache, prefix: str) -> bool:
    """Whether ``prefix`` belongs to a revoked or expired API key."""
    return await cache.has_dead_api_key(prefix, _now_iso())


async def dead_key_prefixes(cache: UnifiedCache) -> set[str]:
    """Every prefix whose API key was revoked or has expired."""
    return await cache.list_dead_api_key_prefixes(_now_iso())


async def _count_unacked_for_pair(cache: UnifiedCache, *, to_prefix: str, from_prefix: str) -> int:
    """Count unacked messages from one sender to one recipient — used for backpressure."""
    return await cache.count_unacked_messages(to_prefix=to_prefix, from_prefix=from_prefix)


def _pending_limit_exceeded(pending: int, *, from_prefix: str, to_prefix: str) -> ValidationError:
    return ValidationError(
        field="to_prefix",
        reason=(
            f"pending_limit_exceeded; {pending} unacked messages from "
            f"{from_prefix!r} to {to_prefix!r} (cap={MAX_UNACKED_PER_PAIR}). "
            f"Recipient must ack_messages older messages first."
        ),
    )


@dataclass(slots=True, frozen=True)
class SentPost:
    """One send: the inbox row each recipient got, the chat they share, and whether it is held."""

    post_id: str
    chat_id: str | None
    held: str | None
    mentions: Mentions
    messages: tuple[Message, ...]


@requires_scope("write")
async def send(
    cache: UnifiedCache,
    wake: WakeRegistry,
    *,
    from_prefix: str,
    to_prefix: str,
    body: str,
    reply_to: str | None = None,
    chat_id: str | None = None,
    publish_event: EventPublisher | None = None,
) -> Message:
    """Send ``body`` to one agent (see ``send_post``) and return its inbox row."""
    sent = await send_post(
        cache,
        wake,
        from_prefix=from_prefix,
        to_prefixes=[to_prefix],
        body=body,
        reply_to=reply_to,
        chat_id=chat_id,
        publish_event=publish_event,
    )
    return sent.messages[0]


@requires_scope("write")
async def _needs_the_person(
    cache: UnifiedCache, recipients: Sequence[str], held: str | None
) -> bool:
    return held == "approval" or bool(await chat_routing.owners_among(cache, list(recipients)))


# The start of a post a notice repeats; the page shortens it further to fit one line.
NOTICE_CHARS: Final = 200


async def _notice_for_person(
    cache: UnifiedCache,
    *,
    post_id: str,
    from_prefix: str,
    recipients: Sequence[str],
    held: str | None,
    body: str,
) -> dict[str, object] | None:
    """What a page tells the person about an agent's post: an answer to them or one to approve."""
    if held == "approval":
        names = await cache.list_agent_names([from_prefix, *recipients])
        return {
            "post": post_id,
            "kind": "approval",
            "author": names.get(from_prefix, from_prefix),
            "to": [names.get(p, p) for p in recipients],
            "text": body[:NOTICE_CHARS],
        }
    if held is not None or await chat_routing.is_owner(cache, from_prefix):
        return None
    if not await chat_routing.owners_among(cache, list(recipients)):
        return None
    names = await cache.list_agent_names([from_prefix])
    return {
        "post": post_id,
        "kind": "answer",
        "author": names.get(from_prefix, from_prefix),
        "text": body[:NOTICE_CHARS],
    }


async def send_post(
    cache: UnifiedCache,
    wake: WakeRegistry,
    *,
    from_prefix: str,
    to_prefixes: Sequence[str],
    body: str,
    reply_to: str | None = None,
    chat_id: str | None = None,
    mentions: Mentions = None,
    publish_event: EventPublisher | None = None,
) -> SentPost:
    """Write one message to each recipient in one chat and wake those it is not held from.

    Recipients must already be registered — silent black-hole sends are a surprising failure
    mode. The sender does NOT need a prior register call; the first send auto-creates its row
    with ``display_name = prefix`` so a later registration can overwrite it. The chat follows
    ``chat_routing.chat_for_send``; an agent's message to another agent in an Approve-each chat
    is held until the owner sends it.
    """
    recipients = list(dict.fromkeys(to_prefixes))
    body_bytes = _check_send(from_prefix, recipients, body, reply_to)
    if len(recipients) > 1 and chat_id is None:
        raise ValidationError(field="chat", reason="a message to several agents needs a chat")
    for to_prefix in recipients:
        await _check_recipient(cache, from_prefix=from_prefix, to_prefix=to_prefix)

    # Auto-register sender so list_agents shows them and so the FK-like
    # invariant (every message references a known agent) holds.
    if not await _agent_exists(cache, from_prefix):
        await register(cache, prefix=from_prefix, display_name=from_prefix)
    else:
        await _touch_last_seen(cache, from_prefix)

    chat = await chat_routing.chat_for_send(
        cache, sender=from_prefix, recipient=recipients[0], chat_id=chat_id, reply_to=reply_to
    )
    answered = None
    if reply_to is not None:
        answered = await _check_reply_to(cache, reply_to, sender=from_prefix, chat=chat)
    sender_is_owner = await chat_routing.is_owner(cache, from_prefix)
    if chat is not None and not sender_is_owner:
        await _refuse_repeat(cache, chat.id, from_prefix, recipients, body, reply_to)
    hop = chat_routing.hop_after(answered, sender_is_owner=sender_is_owner)
    holds = {
        await chat_routing.hold_for(cache, chat, sender=from_prefix, recipient=r, hop=hop)
        for r in recipients
    }
    if len(holds) > 1:
        raise ValidationError(field="to_prefixes", reason="send held and open messages apart")
    held = holds.pop()
    message_ids = [new_ulid() for _ in recipients]
    now = _now_iso()
    if chat is None:
        inserted = await cache.insert_agent_message(
            message_id=message_ids[0],
            from_prefix=from_prefix,
            to_prefix=recipients[0],
            reply_to=reply_to,
            body=body,
            created_at=now,
            max_unacked=MAX_UNACKED_PER_PAIR,
        )
    else:
        inserted = await cache.insert_post(
            chat_id=chat.id,
            post_id=message_ids[0],
            message_ids=message_ids,
            to_prefixes=recipients,
            from_prefix=from_prefix,
            body=body,
            reply_to=reply_to,
            mentions=mentions,
            held=held,
            notice=False,
            created_at=now,
            max_unacked=MAX_UNACKED_PER_PAIR,
            hop=hop,
        )
    if not inserted:
        for to_prefix in recipients:
            await _check_recipient(cache, from_prefix=from_prefix, to_prefix=to_prefix)
        raise _pending_limit_exceeded(
            MAX_UNACKED_PER_PAIR, from_prefix=from_prefix, to_prefix=recipients[0]
        )

    if chat is not None:
        if chat.archived_at is not None and await _needs_the_person(cache, recipients, held):
            # As an archived mail thread comes back on a reply: the person would not see it.
            await cache.update_chat(chat.id, archived_at=None)
        change = "post" if held is None else "held"
        notify = await _notice_for_person(
            cache,
            post_id=message_ids[0],
            from_prefix=from_prefix,
            recipients=recipients,
            held=held,
            body=body,
        )
        await announce_chat(cache, publish_event, chat_id=chat.id, change=change, notify=notify)
    if held is None:
        for message_id, to_prefix in zip(message_ids, recipients, strict=True):
            await announce_delivery(
                cache,
                wake,
                publish_event,
                message_id=message_id,
                from_prefix=from_prefix,
                to_prefix=to_prefix,
            )
    logger.info(
        "agent_message_sent",
        extra={
            "message_id": message_ids[0],
            "from_prefix": from_prefix,
            "to_prefixes": recipients,
            "chat_id": chat.id if chat else None,
            "held": held,
            "bytes": len(body_bytes),
            "is_reply": reply_to is not None,
            "hop": hop,
        },
    )
    return SentPost(
        post_id=message_ids[0],
        chat_id=chat.id if chat else None,
        held=held,
        mentions=mentions,
        messages=tuple(
            Message(
                id=message_id,
                from_prefix=from_prefix,
                to_prefix=to_prefix,
                reply_to=reply_to,
                body=body,
                created_at=now,
                acked_at=None,
            )
            for message_id, to_prefix in zip(message_ids, recipients, strict=True)
        ),
    )


def _check_send(
    from_prefix: str, recipients: Sequence[str], body: str, reply_to: str | None
) -> bytes:
    """Reject a malformed send before touching the database; returns the body's bytes."""
    if not from_prefix:
        raise ValidationError(field="from_prefix", reason="sender prefix must be non-empty")
    if not recipients or not all(recipients):
        raise ValidationError(field="to_prefix", reason="recipient prefix must be non-empty")
    if from_prefix in recipients:
        raise ValidationError(field="to_prefix", reason="cannot send to self")
    body_bytes = check_body(body)
    if reply_to is not None and not reply_to:
        raise ValidationError(field="reply_to", reason="reply_to must be non-empty if provided")
    return body_bytes


def _same_words(body: str) -> str:
    return " ".join(body.split()).casefold()


async def _refuse_repeat(
    cache: UnifiedCache,
    chat_id: str,
    sender: str,
    recipients: Sequence[str],
    body: str,
    reply_to: str | None,
) -> None:
    """Refuse a message that repeats one ``sender`` sent in the chat within DUPLICATE_ASK_WINDOW:
    the same words to the same agents, answering the same message."""
    now = datetime.now(UTC)
    since = (now - DUPLICATE_ASK_WINDOW).isoformat()
    words, to = _same_words(body), set(recipients)
    for post in await cache.list_posts_from(chat_id, sender, since=since):
        if (
            not post.notice
            and post.reply_to == reply_to
            and {m.to_prefix for m in post.messages} == to
            and _same_words(post.body) == words
        ):
            names = await cache.list_agent_names(list(recipients))
            who = ", ".join(names.get(p, p) for p in recipients)
            minutes = int((now - datetime.fromisoformat(post.created_at)).total_seconds() // 60)
            when = "under a minute" if minutes < 1 else f"{minutes} min"
            raise DuplicateAskError(
                f"duplicate_ask: you sent the same message to {who} {when} ago; it was not sent "
                "again. Wait for the answer instead of repeating it.",
                details={"post_id": post.post_id},
            )


async def _check_reply_to(
    cache: UnifiedCache, reply_to: str, *, sender: str, chat: StoredChat | None
) -> StoredChatMessage | None:
    """The chat message being answered (None between people); refuse a reply to a message the
    sender cannot see: one in another chat, or still held.

    The chat holds the sender, so a message in it is one the sender saw; between people (no
    chat) the sender must be one of the message's two ends.
    """
    target = None
    if chat is None:
        ends = await cache.get_agent_message_ends(reply_to)
        visible = ends is not None and sender in ends
    else:
        target = await cache.get_chat_message(reply_to)
        visible = (
            target is not None
            and target.chat_id == chat.id
            and (
                target.held is None
                or target.from_prefix == sender
                or await chat_routing.is_owner(cache, sender)
            )
        )
    if not visible:
        raise NotFoundError(f"message not found in this chat: {reply_to}")
    return target


def check_body(body: str) -> bytes:
    """Refuse an empty or oversized message body; returns its UTF-8 bytes."""
    if not body.strip():
        raise ValidationError(field="body", reason="must not be empty")
    body_bytes = body.encode("utf-8")
    if len(body_bytes) > MAX_BODY_BYTES:
        raise ValidationError(
            field="body",
            reason=f"message_too_large: that message is too large (limit {MAX_BODY_BYTES} bytes).",
        )
    return body_bytes


async def _check_recipient(cache: UnifiedCache, *, from_prefix: str, to_prefix: str) -> None:
    if await is_key_dead(cache, to_prefix):
        raise NotFoundError(f"agent {to_prefix!r} is gone: its API key was revoked or expired")
    # The owner can always be written to, registered or not.
    if not await _agent_exists(cache, to_prefix) and not await chat_routing.is_owner(
        cache, to_prefix
    ):
        raise NotFoundError(
            f"agent {to_prefix!r} not found: no agent with that prefix has registered, "
            "so the message cannot be delivered"
        )
    pending = await _count_unacked_for_pair(cache, to_prefix=to_prefix, from_prefix=from_prefix)
    if pending >= MAX_UNACKED_PER_PAIR:
        raise _pending_limit_exceeded(pending, from_prefix=from_prefix, to_prefix=to_prefix)


async def announce_chat(
    cache: UnifiedCache,
    publish_event: EventPublisher | None,
    *,
    chat_id: str,
    change: str,
    notify: dict[str, object] | None = None,
) -> None:
    """Tell subscribers that ``chat_id`` changed (post, held, status, mode or members).

    ``notify`` is what a page may tell the person about the change: only the person's own
    sessions hear agent events.
    """
    if publish_event is None:
        return
    event: dict[str, object] = {"type": CHAT_EVENT_TYPE, "chat": chat_id, "change": change}
    if notify is not None:
        event["notify"] = notify

    async def announce() -> None:
        await publish_event(event)

    await cache.defer_until_commit(announce)


async def post_notice(
    cache: UnifiedCache,
    publish_event: EventPublisher | None,
    *,
    chat_id: str,
    to_prefix: str,
    body: str,
    reply_to: str | None,
    change: str = "post",
) -> str:
    """A line from this server in a chat, to ``to_prefix``: never held and never answered.

    Raises when ``to_prefix`` already has as many unread lines from this server as a pair may
    hold, so a caller in a transaction keeps what the notice was meant to explain.
    """
    notice_id = new_ulid()
    inserted = await cache.insert_post(
        chat_id=chat_id,
        post_id=notice_id,
        message_ids=[notice_id],
        to_prefixes=[to_prefix],
        from_prefix=LOOPBACK_PREFIX,
        body=body,
        reply_to=reply_to,
        mentions=None,
        held=None,
        notice=True,
        created_at=_now_iso(),
        max_unacked=MAX_UNACKED_PER_PAIR,
    )
    if not inserted:
        raise _pending_limit_exceeded(
            MAX_UNACKED_PER_PAIR, from_prefix=LOOPBACK_PREFIX, to_prefix=to_prefix
        )
    await announce_chat(cache, publish_event, chat_id=chat_id, change=change)
    return notice_id


async def announce_delivery(
    cache: UnifiedCache,
    wake: WakeRegistry,
    publish_event: EventPublisher | None,
    *,
    message_id: str,
    from_prefix: str,
    to_prefix: str,
) -> None:
    """Wake ``to_prefix`` and tell subscribers, once the row is committed."""

    async def announce() -> None:
        # Waiters re-read on wake, so only once the row is committed (a keyed send commits later).
        wake.wake(to_prefix)
        # No body in the frame: subscribers fetch via drain_messages, keeping the bus cheap.
        if publish_event is not None:
            await publish_event(
                {
                    "type": AGENT_MESSAGE_EVENT_TYPE,
                    "recipient_prefix": to_prefix,
                    "from_prefix": from_prefix,
                    "message_id": message_id,
                }
            )

    await cache.defer_until_commit(announce)


async def _select_inbox(
    cache: UnifiedCache,
    *,
    recipient_prefix: str,
    from_prefix: str | None,
    after_message_id: str | None,
    limit: int,
) -> list[Message]:
    rows = await cache.list_inbox_messages(
        recipient_prefix=recipient_prefix,
        from_prefix=from_prefix,
        after_message_id=after_message_id,
        limit=limit,
    )
    await _mark_delivered(cache, rows, to_prefix=recipient_prefix)
    return [_message(r) for r in rows]


async def _mark_delivered(
    cache: UnifiedCache, rows: list[dict[str, Any]], *, to_prefix: str
) -> None:
    """Record that ``to_prefix`` received the rows addressed to it, so they can no longer change."""
    mine = [str(r["id"]) for r in rows if r["to_prefix"] == to_prefix]
    if mine:
        await cache.mark_agent_messages_delivered(mine, at=_now_iso())


async def recv(
    cache: UnifiedCache,
    wake: WakeRegistry,
    *,
    recipient_prefix: str,
    from_prefix: str | None = None,
    after_message_id: str | None = None,
    wait_secs: int = 0,
    limit: int = DEFAULT_LIST_LIMIT,
) -> list[Message]:
    """Fetch (or wait for) inbox messages for ``recipient_prefix``.

    Without ``after_message_id`` only unacked messages are returned; with it, every message
    after that id. ``wait_secs == 0`` → poll-only, returns immediately.
    ``wait_secs > 0`` → if nothing matches, block until a matching message arrives or the
    time runs out. Returning
    ``[]`` after a timeout is a normal outcome, not an error; so is ``[]`` when the
    recipient's own API key is revoked during the wait, which ends the poll early.
    """
    if not recipient_prefix:
        raise ValidationError(field="recipient_prefix", reason="recipient prefix must be non-empty")
    if wait_secs < 0:
        raise ValidationError(field="wait_secs", reason="wait_secs must be >= 0")
    if wait_secs > MAX_WAIT_SECS:
        logger.warning(
            "agent_recv_wait_clamped",
            extra={"requested": wait_secs, "clamped_to": MAX_WAIT_SECS},
        )
        wait_secs = MAX_WAIT_SECS
    if limit <= 0 or limit > MAX_LIST_LIMIT:
        limit = DEFAULT_LIST_LIMIT

    await _touch_last_seen(cache, recipient_prefix)

    rows = await _select_inbox(
        cache,
        recipient_prefix=recipient_prefix,
        from_prefix=from_prefix,
        after_message_id=after_message_id,
        limit=limit,
    )
    if rows or wait_secs == 0:
        return rows

    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_secs
    async with wake.waiting(recipient_prefix) as wakeup:
        while (remaining := deadline - loop.time()) > 0:
            # Re-read under the registered waiter so a send between select and wait is not lost.
            rows = await _select_inbox(
                cache,
                recipient_prefix=recipient_prefix,
                from_prefix=from_prefix,
                after_message_id=after_message_id,
                limit=limit,
            )
            if rows or wake.closing:  # on shutdown, answer with whatever is there now
                return rows
            if await is_key_dead(cache, recipient_prefix):
                return []
            # A wake may come from a sender the filter skips, so every wake loops to look again.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    wakeup.wait(), timeout=min(remaining, _REVOCATION_CHECK_SECS)
                )
    return []


# Acking touches only the caller's own inbox, so a read key may do it; otherwise its unacked
# count would climb until every sender is refused.
@requires_scope("read")
async def ack(cache: UnifiedCache, *, prefix: str, message_id: str) -> Message:
    """Mark a message as read by its recipient.

    Idempotent: a second ack returns the existing row unchanged. The
    recipient's prefix must match the row's ``to_prefix`` — acking someone
    else's message raises NotFoundError.
    """
    if not prefix:
        raise ValidationError(field="prefix", reason="prefix must be non-empty")
    if not message_id:
        raise ValidationError(field="message_id", reason="message_id must be non-empty")
    row = await cache.mark_agent_message_acked(message_id, to_prefix=prefix, at=_now_iso())
    if row is None:
        raise NotFoundError(f"agent message not found: {message_id}")
    return _message(row)


async def ack_many(cache: UnifiedCache, *, prefix: str, message_ids: list[str]) -> list[Message]:
    """Ack several messages to ``prefix`` at once, in the order given; all or none.

    Up to MAX_LIST_LIMIT ids; one that is not addressed to ``prefix`` raises NotFoundError
    naming it and acks nothing. Already-acked messages are returned unchanged.
    """
    if not prefix:
        raise ValidationError(field="prefix", reason="prefix must be non-empty")
    if not message_ids or len(message_ids) > MAX_LIST_LIMIT:
        raise ValidationError(
            field="message_ids", reason=f"message_ids takes 1-{MAX_LIST_LIMIT} ids"
        )
    rows, missing = await cache.mark_agent_messages_acked(
        message_ids, to_prefix=prefix, at=_now_iso()
    )
    if missing:
        raise NotFoundError(f"agent message not found: {', '.join(missing[:5])}")
    return [_message(r) for r in rows]


@dataclass(slots=True, frozen=True)
class DrainPage:
    """One drain: the leased messages, whether more wait, and the token that acks them."""

    messages: list[Message]
    more: bool
    lease: str | None


@requires_scope("read")
async def drain_inbox(
    cache: UnifiedCache,
    *,
    prefix: str,
    max_messages: int | None = None,
    ack: str | None = None,
    ack_through: str | None = None,
) -> list[Message]:
    """Lease and return the oldest unread messages to ``prefix``; see ``drain_page``."""
    page = await drain_page(
        cache, prefix=prefix, max_messages=max_messages, ack=ack, ack_through=ack_through
    )
    return page.messages


@requires_scope("read")
async def drain_page(
    cache: UnifiedCache,
    *,
    prefix: str,
    max_messages: int | None = None,
    ack: str | None = None,
    ack_through: str | None = None,
) -> DrainPage:
    """Ack the batch the caller names, then lease the next messages under a new token.

    One call for push handlers (Claude Monitor, Codex bridge). ``ack`` is the ``lease`` an earlier
    drain returned: it acks exactly that batch, so a retry after a lost answer, which names no
    lease, settles nothing it did not see. ``ack_through`` names the last message the caller
    handled in a batch: that batch's messages up to it are acked and its later ones handed out
    again at once. A batch nobody acks comes back once its lease (``DRAIN_LEASE``) runs out.
    Acking frees the sender's per-pair budget.
    """
    if not prefix:
        raise ValidationError(field="prefix", reason="prefix must be non-empty")
    if max_messages is not None and max_messages < 1:
        raise ValidationError(field="max_messages", reason="max_messages must be >= 1")
    through: tuple[str, str] | None = None
    if ack_through is not None:
        ends = await cache.get_agent_message_ends(ack_through)
        if ends is None or ends[1] != prefix:
            raise NotFoundError(f"message not found in your inbox: {ack_through}")
        lease, handed_out = await cache.get_agent_message_lease(ack_through)
        if not handed_out:
            raise NotFoundError(f"message was not delivered to you by a drain: {ack_through}")
        through = (lease, ack_through) if lease is not None else None
    now = datetime.now(UTC)
    await _touch_last_seen(cache, prefix)
    lease_id = new_ulid()
    rows, more = await cache.mark_inbox_drained(
        prefix,
        now=now.isoformat(),
        lease_until=(now + DRAIN_LEASE).isoformat(),
        limit=max_messages if max_messages is not None else MAX_LIST_LIMIT,
        lease_id=lease_id,
        ack=ack,
        ack_through=through,
    )
    return DrainPage([_message(r) for r in rows], more, lease_id if rows else None)


async def has_unacked(cache: UnifiedCache, *, prefix: str) -> bool:
    """Whether any message addressed to ``prefix`` is still unacked."""
    return await cache.has_unacked_messages(prefix)


async def prune_messages(cache: UnifiedCache, *, now: datetime) -> int:
    """Drop old read or declined messages and old unread ones nobody can read; how many went."""
    return await cache.prune_agent_messages(
        now=now.isoformat(),
        read_before=(now - ACKED_MESSAGE_RETENTION).isoformat(),
        unread_gone_before=(now - UNREAD_TO_GONE_RETENTION).isoformat(),
    )


async def list_agents(
    cache: UnifiedCache, *, seen_within: timedelta | None = ACTIVE_AGENT_WINDOW
) -> list[Agent]:
    """Registered agents whose key still works and that were seen within ``seen_within``
    (``None``: any time), most-recently-seen first."""
    now = datetime.now(UTC)
    since = (now - seen_within).isoformat() if seen_within is not None else ""
    rows = await cache.list_live_agents(now=now.isoformat(), seen_since=since)
    cards = await cache.list_agent_cards()
    return [_agent(r, cards.get(str(r["prefix"]))) for r in rows]


def effective_list_limit(limit: int) -> int:
    """The rows a history read fetches: ``limit`` clamped to 1..MAX_LIST_LIMIT + 1.

    The one row past the largest page lets a caller tell the last page without a count.
    """
    return max(1, min(limit, MAX_LIST_LIMIT + 1))


async def list_messages(
    cache: UnifiedCache,
    *,
    prefix: str,
    with_prefix: str,
    limit: int = DEFAULT_LIST_LIMIT,
    before_message_id: str | None = None,
) -> list[Message]:
    """Paged conversation history between ``prefix`` and ``with_prefix``.

    Returns BOTH directions of the thread (messages from prefix→with_prefix
    AND from with_prefix→prefix), newest first. Use ``before_message_id`` to
    page backward in time.
    """
    if not prefix or not with_prefix:
        raise ValidationError(
            field="prefix", reason="prefix and with_prefix must both be non-empty"
        )
    limit = effective_list_limit(limit)
    rows = await cache.list_thread_messages(
        prefix, with_prefix, before_message_id=before_message_id, limit=limit
    )
    await _mark_delivered(cache, rows, to_prefix=prefix)
    return [_message(r) for r in rows]


async def recent_messages(
    cache: UnifiedCache,
    *,
    limit: int = DEFAULT_LIST_LIMIT,
    before_message_id: str | None = None,
) -> list[Message]:
    """The newest messages across every agent pair, newest first (for the human-facing thread)."""
    limit = effective_list_limit(limit)
    rows = await cache.list_recent_messages(before_message_id=before_message_id, limit=limit)
    return [_message(r) for r in rows]


__all__ = [
    "ABOUT_MAX",
    "ACTIVE_AGENT_WINDOW",
    "AGENT_MESSAGE_EVENT_TYPE",
    "CHAT_EVENT_TYPE",
    "DEFAULT_LIST_LIMIT",
    "DISPLAY_NAME_MAX",
    "DRAIN_LEASE",
    "DUPLICATE_ASK_WINDOW",
    "LOOPBACK_PREFIX",
    "MAX_BODY_BYTES",
    "MAX_HOPS",
    "MAX_LIST_LIMIT",
    "MAX_UNACKED_PER_PAIR",
    "MAX_WAIT_SECS",
    "UNREAD_TO_GONE_RETENTION",
    "Agent",
    "DrainPage",
    "EventPublisher",
    "Message",
    "SentPost",
    "ack",
    "ack_many",
    "announce_chat",
    "announce_delivery",
    "check_body",
    "drain_inbox",
    "drain_page",
    "effective_list_limit",
    "has_unacked",
    "list_agents",
    "list_messages",
    "post_notice",
    "prune_messages",
    "recent_messages",
    "recv",
    "register",
    "send",
    "send_post",
]
