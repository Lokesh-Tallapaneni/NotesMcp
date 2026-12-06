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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from notesmcp.core import limits
from notesmcp.core.errors import AdapterError, NotFoundError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.security.scope import requires_scope

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache.unified import UnifiedCache

# Signature of the event-bus publish callable — matches
# AggregatorService.publish_event so we can pass it directly.
EventPublisher = Callable[[dict[str, Any]], Awaitable[None]]

# Event type emitted on every successful send. WebSocket / SSE subscribers
# filter on this to build a push channel.
AGENT_MESSAGE_EVENT_TYPE: Final[str] = "agent_message"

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
# An agent not seen for this long is left out of the roster and broadcasts (each keyless stdio
# session registers its own prefix, so old ones would otherwise stay forever).
ACTIVE_AGENT_WINDOW: Final[timedelta] = timedelta(days=7)
DISPLAY_NAME_MAX: Final[int] = 64
DEFAULT_LIST_LIMIT: Final[int] = limits.DEFAULT_MESSAGE_PAGE
MAX_LIST_LIMIT: Final[int] = limits.MAX_MESSAGE_PAGE
LOOPBACK_PREFIX: Final[str] = "__local__"


@dataclass(slots=True, frozen=True)
class Agent:
    """Public view of a registered agent."""

    prefix: str
    display_name: str
    registered_at: str
    last_seen_at: str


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


@requires_scope("write")
async def register(cache: UnifiedCache, *, prefix: str, display_name: str) -> Agent:
    """Create or update an agent's display name + last_seen.

    Idempotent: re-registering with the same display_name only bumps
    last_seen_at. Re-registering with a different display_name overwrites it.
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
    now = _now_iso()
    async with cache.transaction() as conn:
        await conn.execute(
            """
            INSERT INTO agents (prefix, display_name, registered_at, last_seen_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(prefix) DO UPDATE SET
              display_name  = excluded.display_name,
              last_seen_at  = excluded.last_seen_at
            """,
            (prefix, display_name, now, now),
        )
        async with conn.execute(
            "SELECT prefix, display_name, registered_at, last_seen_at FROM agents WHERE prefix=?",
            (prefix,),
        ) as cur:
            row = await cur.fetchone()
    if row is None:
        # Post-write invariant: the row we just upserted must be visible on read.
        raise AdapterError(backend="agents", message=f"agent row {prefix!r} vanished after upsert")
    return Agent(
        prefix=str(row["prefix"]),
        display_name=str(row["display_name"]),
        registered_at=str(row["registered_at"]),
        last_seen_at=str(row["last_seen_at"]),
    )


async def _touch_last_seen(cache: UnifiedCache, prefix: str) -> None:
    """Bump last_seen_at without changing display_name. Best-effort."""
    async with cache.transaction() as conn:
        await conn.execute("UPDATE agents SET last_seen_at=? WHERE prefix=?", (_now_iso(), prefix))


async def _agent_exists(cache: UnifiedCache, prefix: str) -> bool:
    async with (
        cache.connect() as conn,
        conn.execute("SELECT 1 FROM agents WHERE prefix=? LIMIT 1", (prefix,)) as cur,
    ):
        return (await cur.fetchone()) is not None


# Prefixes whose API key no longer authenticates (revoked or expired).
_DEAD_KEYS_SQL = (
    "SELECT prefix FROM api_keys WHERE revoked_at IS NOT NULL "
    "OR (expires_at IS NOT NULL AND expires_at <= ?)"
)
# How often an open long-poll re-checks that its own key still works.
_REVOCATION_CHECK_SECS = 2.0


async def is_key_dead(cache: UnifiedCache, prefix: str) -> bool:
    """Whether ``prefix`` belongs to a revoked or expired API key."""
    async with (
        cache.connect() as conn,
        conn.execute(
            f"SELECT 1 FROM ({_DEAD_KEYS_SQL}) WHERE prefix = ? LIMIT 1", (_now_iso(), prefix)
        ) as cur,
    ):
        return (await cur.fetchone()) is not None


async def _count_unacked_for_pair(cache: UnifiedCache, *, to_prefix: str, from_prefix: str) -> int:
    """Count unacked messages from one sender to one recipient — used for backpressure."""
    async with (
        cache.connect() as conn,
        conn.execute(
            "SELECT COUNT(*) AS n FROM agent_messages "
            "WHERE to_prefix=? AND from_prefix=? AND acked_at IS NULL",
            (to_prefix, from_prefix),
        ) as cur,
    ):
        row = await cur.fetchone()
    return int(row["n"]) if row is not None else 0


def _pending_limit_exceeded(pending: int, *, from_prefix: str, to_prefix: str) -> ValidationError:
    return ValidationError(
        field="to_prefix",
        reason=(
            f"pending_limit_exceeded; {pending} unacked messages from "
            f"{from_prefix!r} to {to_prefix!r} (cap={MAX_UNACKED_PER_PAIR}). "
            f"Recipient must ack_messages older messages first."
        ),
    )


@requires_scope("write")
async def send(
    cache: UnifiedCache,
    wake: WakeRegistry,
    *,
    from_prefix: str,
    to_prefix: str,
    body: str,
    reply_to: str | None = None,
    publish_event: EventPublisher | None = None,
) -> Message:
    """Insert a message and signal the recipient's waiters.

    Recipient must already be registered — silent black-hole sends are a
    surprising failure mode. Sender does NOT need a prior register call; the
    first send auto-creates the sender row with ``display_name = prefix`` so
    later registrations can overwrite it.
    """
    if not from_prefix:
        raise ValidationError(field="from_prefix", reason="sender prefix must be non-empty")
    if not to_prefix:
        raise ValidationError(field="to_prefix", reason="recipient prefix must be non-empty")
    if from_prefix == to_prefix:
        raise ValidationError(field="to_prefix", reason="cannot send to self")
    if not body:
        raise ValidationError(field="body", reason="empty_body")
    body_bytes = body.encode("utf-8")
    if len(body_bytes) > MAX_BODY_BYTES:
        raise ValidationError(
            field="body",
            reason=f"message_too_large: that message is too large (limit {MAX_BODY_BYTES} bytes).",
        )

    if await is_key_dead(cache, to_prefix):
        raise NotFoundError(f"agent {to_prefix!r} is gone: its API key was revoked or expired")
    if not await _agent_exists(cache, to_prefix):
        raise ValidationError(
            field="to_prefix",
            reason=(
                f"unknown_recipient: no agent with the prefix {to_prefix!r} has registered yet, "
                "so the message cannot be delivered."
            ),
        )

    pending = await _count_unacked_for_pair(cache, to_prefix=to_prefix, from_prefix=from_prefix)
    if pending >= MAX_UNACKED_PER_PAIR:
        raise _pending_limit_exceeded(pending, from_prefix=from_prefix, to_prefix=to_prefix)

    if reply_to is not None and not reply_to:
        raise ValidationError(field="reply_to", reason="reply_to must be non-empty if provided")

    # Auto-register sender so list_agents shows them and so the FK-like
    # invariant (every message references a known agent) holds.
    if not await _agent_exists(cache, from_prefix):
        await register(cache, prefix=from_prefix, display_name=from_prefix)
    else:
        await _touch_last_seen(cache, from_prefix)

    message_id = new_ulid()
    now = _now_iso()
    # The cap is checked by the INSERT itself, so concurrent sends cannot all pass it.
    async with cache.transaction() as conn:
        cur = await conn.execute(
            """
            INSERT INTO agent_messages
              (id, from_prefix, to_prefix, reply_to, body, created_at)
            SELECT ?, ?, ?, ?, ?, ?
            WHERE (SELECT COUNT(*) FROM agent_messages
                   WHERE to_prefix = ? AND from_prefix = ? AND acked_at IS NULL) < ?
            """,
            (
                message_id,
                from_prefix,
                to_prefix,
                reply_to,
                body,
                now,
                to_prefix,
                from_prefix,
                MAX_UNACKED_PER_PAIR,
            ),
        )
        inserted = cur.rowcount
        await cur.close()
        expired = (datetime.now(UTC) - ACKED_MESSAGE_RETENTION).isoformat()
        await conn.execute(
            "DELETE FROM agent_messages WHERE acked_at IS NOT NULL AND created_at < ?", (expired,)
        )
    if inserted != 1:
        pending = await _count_unacked_for_pair(cache, to_prefix=to_prefix, from_prefix=from_prefix)
        raise _pending_limit_exceeded(pending, from_prefix=from_prefix, to_prefix=to_prefix)
    # Wake any current waiters on to_prefix AFTER the commit so their re-read
    # is guaranteed to see the row.
    wake.wake(to_prefix)
    # Emit for out-of-process subscribers (WebSocket push, SSE). Body is
    # deliberately NOT in the frame — subscribers fetch via drain_messages
    # so the event bus stays cheap and large bodies aren't double-encoded.
    if publish_event is not None:
        await publish_event(
            {
                "type": AGENT_MESSAGE_EVENT_TYPE,
                "recipient_prefix": to_prefix,
                "from_prefix": from_prefix,
                "message_id": message_id,
            }
        )
    logger.info(
        "agent_message_sent",
        extra={
            "message_id": message_id,
            "from_prefix": from_prefix,
            "to_prefix": to_prefix,
            "bytes": len(body_bytes),
            "is_reply": reply_to is not None,
        },
    )
    return Message(
        id=message_id,
        from_prefix=from_prefix,
        to_prefix=to_prefix,
        reply_to=reply_to,
        body=body,
        created_at=now,
        acked_at=None,
    )


async def _select_inbox(
    cache: UnifiedCache,
    *,
    recipient_prefix: str,
    from_prefix: str | None,
    after_message_id: str | None,
    limit: int,
) -> list[Message]:
    sql = ["SELECT id, from_prefix, to_prefix, reply_to, body, created_at, acked_at"]
    sql.append("FROM agent_messages WHERE to_prefix = ?")
    params: list[object] = [recipient_prefix]
    if from_prefix is not None:
        sql.append("AND from_prefix = ?")
        params.append(from_prefix)
    if after_message_id is not None:
        # Insertion order (rowid, taken under the write lock) holds across processes; a ULID minted
        # by another process in the same millisecond can sort below a cursor already read.
        sql.append(
            "AND (rowid > (SELECT rowid FROM agent_messages WHERE id = ?) "
            "OR (NOT EXISTS (SELECT 1 FROM agent_messages WHERE id = ?) AND id > ?))"
        )
        params.extend([after_message_id] * 3)
    else:
        sql.append("AND acked_at IS NULL")  # without a cursor, only what is still to be handled
    sql.append("ORDER BY rowid ASC LIMIT ?")
    params.append(limit)
    async with (
        cache.connect() as conn,
        conn.execute(" ".join(sql), params) as cur,
    ):
        rows = [dict(row) async for row in cur]
    return [
        Message(
            id=str(r["id"]),
            from_prefix=str(r["from_prefix"]),
            to_prefix=str(r["to_prefix"]),
            reply_to=str(r["reply_to"]) if r["reply_to"] else None,
            body=str(r["body"]),
            created_at=str(r["created_at"]),
            acked_at=str(r["acked_at"]) if r["acked_at"] else None,
        )
        for r in rows
    ]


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
    async with wake.waiting(recipient_prefix) as event:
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
                await asyncio.wait_for(event.wait(), timeout=min(remaining, _REVOCATION_CHECK_SECS))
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
    async with cache.transaction() as conn:
        async with conn.execute(
            "SELECT id, from_prefix, to_prefix, reply_to, body, created_at, acked_at "
            "FROM agent_messages WHERE id=? AND to_prefix=?",
            (message_id, prefix),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            raise NotFoundError(f"agent message not found: {message_id}")
        acked_at = row["acked_at"]
        if acked_at is None:
            acked_at = _now_iso()
            await conn.execute(
                "UPDATE agent_messages SET acked_at=? WHERE id=?",
                (acked_at, message_id),
            )
    return Message(
        id=str(row["id"]),
        from_prefix=str(row["from_prefix"]),
        to_prefix=str(row["to_prefix"]),
        reply_to=str(row["reply_to"]) if row["reply_to"] else None,
        body=str(row["body"]),
        created_at=str(row["created_at"]),
        acked_at=str(acked_at),
    )


@requires_scope("read")
async def drain_inbox(
    cache: UnifiedCache, *, prefix: str, limit: int | None = None
) -> list[Message]:
    """Fetch unacked messages addressed to ``prefix`` AND ack them atomically.

    Purpose: one-call drain for push-notification handlers (Claude Monitor,
    Codex bridge) — avoids the drain-then-ack loop callers would otherwise
    write themselves. Different from ``recv(wait_secs=0)`` in two ways:
    it returns ONLY unacked rows (not a cursor-scan of everything), and it
    marks them acked as part of the same transaction so a re-drain returns
    an empty list. The ack is what frees the sender's per-pair backpressure
    budget, so push handlers should call this instead of ``recv``.

    ``limit`` caps how many rows are acked+returned in one call. When set,
    the oldest unacked messages ship first (id ASC); the remainder stay
    unacked so a follow-up call can drain them without losing delivery.
    """
    if not prefix:
        raise ValidationError(field="prefix", reason="prefix must be non-empty")
    if limit is not None and limit < 1:
        raise ValidationError(field="limit", reason="limit must be >= 1")
    now = _now_iso()
    await _touch_last_seen(cache, prefix)
    # UPDATE ... RETURNING is a single statement, so the ack and the read
    # of what got acked are one atomic unit — a concurrent send that lands
    # after the WHERE match cannot slip into the RETURNING output nor be
    # silently acked without delivery. ORDER BY on the RETURNING clause
    # is not portable; sort by id in Python.
    # When limit is set, restrict via `id IN (SELECT ... LIMIT ?)` so the
    # ack is scoped to exactly what gets returned — otherwise a bounded
    # response would silently ack (and lose) messages that never shipped.
    if limit is None:
        stmt = (
            "UPDATE agent_messages SET acked_at=? "
            "WHERE to_prefix=? AND acked_at IS NULL "
            "RETURNING id, from_prefix, to_prefix, reply_to, body, created_at, acked_at"
        )
        params: tuple[Any, ...] = (now, prefix)
    else:
        stmt = (
            "UPDATE agent_messages SET acked_at=? "
            "WHERE id IN ("
            "  SELECT id FROM agent_messages "
            "  WHERE to_prefix=? AND acked_at IS NULL "
            "  ORDER BY id ASC LIMIT ?"
            ") "
            "RETURNING id, from_prefix, to_prefix, reply_to, body, created_at, acked_at"
        )
        params = (now, prefix, limit)
    async with (
        cache.transaction() as conn,
        conn.execute(stmt, params) as cur,
    ):
        rows = [dict(row) async for row in cur]
    rows.sort(key=lambda r: r["id"])
    return [
        Message(
            id=str(r["id"]),
            from_prefix=str(r["from_prefix"]),
            to_prefix=str(r["to_prefix"]),
            reply_to=str(r["reply_to"]) if r["reply_to"] else None,
            body=str(r["body"]),
            created_at=str(r["created_at"]),
            acked_at=now,
        )
        for r in rows
    ]


async def has_unacked(cache: UnifiedCache, *, prefix: str) -> bool:
    """Whether any message addressed to ``prefix`` is still unacked."""
    async with (
        cache.connect() as conn,
        conn.execute(
            "SELECT 1 FROM agent_messages WHERE to_prefix=? AND acked_at IS NULL LIMIT 1",
            (prefix,),
        ) as cur,
    ):
        return (await cur.fetchone()) is not None


async def list_agents(
    cache: UnifiedCache, *, seen_within: timedelta | None = ACTIVE_AGENT_WINDOW
) -> list[Agent]:
    """Registered agents whose key still works and that were seen within ``seen_within``
    (``None``: any time), most-recently-seen first."""
    now = datetime.now(UTC)
    since = (now - seen_within).isoformat() if seen_within is not None else ""
    async with (
        cache.connect() as conn,
        conn.execute(
            "SELECT prefix, display_name, registered_at, last_seen_at FROM agents "
            f"WHERE prefix NOT IN ({_DEAD_KEYS_SQL}) AND last_seen_at >= ? "
            "ORDER BY last_seen_at DESC",
            (now.isoformat(), since),
        ) as cur,
    ):
        rows = [dict(row) async for row in cur]
    return [
        Agent(
            prefix=str(r["prefix"]),
            display_name=str(r["display_name"]),
            registered_at=str(r["registered_at"]),
            last_seen_at=str(r["last_seen_at"]),
        )
        for r in rows
    ]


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
    sql = [
        "SELECT id, from_prefix, to_prefix, reply_to, body, created_at, acked_at",
        "FROM agent_messages",
        "WHERE ((from_prefix=? AND to_prefix=?) OR (from_prefix=? AND to_prefix=?))",
    ]
    params: list[object] = [prefix, with_prefix, with_prefix, prefix]
    if before_message_id is not None:
        sql.append("AND id < ?")
        params.append(before_message_id)
    sql.append("ORDER BY id DESC LIMIT ?")
    params.append(limit)
    async with (
        cache.connect() as conn,
        conn.execute(" ".join(sql), params) as cur,
    ):
        rows = [dict(row) async for row in cur]
    return [
        Message(
            id=str(r["id"]),
            from_prefix=str(r["from_prefix"]),
            to_prefix=str(r["to_prefix"]),
            reply_to=str(r["reply_to"]) if r["reply_to"] else None,
            body=str(r["body"]),
            created_at=str(r["created_at"]),
            acked_at=str(r["acked_at"]) if r["acked_at"] else None,
        )
        for r in rows
    ]


async def recent_messages(
    cache: UnifiedCache,
    *,
    limit: int = DEFAULT_LIST_LIMIT,
    before_message_id: str | None = None,
) -> list[Message]:
    """The newest messages across every agent pair, newest first (for the human-facing thread)."""
    limit = effective_list_limit(limit)
    sql = (
        "SELECT id, from_prefix, to_prefix, reply_to, body, created_at, acked_at "
        "FROM agent_messages"
    )
    params: list[object] = []
    if before_message_id is not None:
        sql += " WHERE id < ?"
        params.append(before_message_id)
    params.append(limit)
    async with (
        cache.connect() as conn,
        conn.execute(sql + " ORDER BY id DESC LIMIT ?", params) as cur,
    ):
        rows = [dict(row) async for row in cur]
    return [
        Message(
            id=str(r["id"]),
            from_prefix=str(r["from_prefix"]),
            to_prefix=str(r["to_prefix"]),
            reply_to=str(r["reply_to"]) if r["reply_to"] else None,
            body=str(r["body"]),
            created_at=str(r["created_at"]),
            acked_at=str(r["acked_at"]) if r["acked_at"] else None,
        )
        for r in rows
    ]


__all__ = [
    "ACTIVE_AGENT_WINDOW",
    "AGENT_MESSAGE_EVENT_TYPE",
    "DEFAULT_LIST_LIMIT",
    "DISPLAY_NAME_MAX",
    "LOOPBACK_PREFIX",
    "MAX_BODY_BYTES",
    "MAX_LIST_LIMIT",
    "MAX_UNACKED_PER_PAIR",
    "MAX_WAIT_SECS",
    "Agent",
    "EventPublisher",
    "Message",
    "ack",
    "drain_inbox",
    "effective_list_limit",
    "has_unacked",
    "list_agents",
    "list_messages",
    "recent_messages",
    "recv",
    "register",
    "send",
]
