"""Outbound webhooks: queue what the change log and the record event log hold, then sign and send.

Each webhook reads ``item_changes`` and, when it asked for record events, ``record_events``, each
after its own cursor; queueing its events and moving the cursors is one transaction, so an event is
queued once. Delivery is at least once: a crash after the POST but before its outcome is stored
sends it again, with the same ``X-NotesMCP-Delivery`` id.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

import httpx

from notesmcp.aggregator.event_context import (
    EventContext,
    contexts_for,
    matching_contexts,
    read_logs,
)
from notesmcp.core.change_log import actor_kind, wants_records, webhook_events
from notesmcp.core.errors import NotesMCPError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.core.waiting import gather_to_end
from notesmcp.security.public_url import (
    check_url,
    is_on_local_network,
    pinned_request,
    resolve_public,
)

if TYPE_CHECKING:
    from notesmcp.cache import StoredAttempt, StoredWebhook
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.core.clock import LocalDay
    from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)

# The credential row that holds a webhook's signing secret: source "webhook:<id>", key "secret".
SECRET_SOURCE_PREFIX: Final[str] = "webhook:"
SECRET_KEY: Final[str] = "secret"
# After the first try fails, retry after these waits, then give up.
RETRY_AFTER: Final[tuple[timedelta, ...]] = tuple(timedelta(minutes=m) for m in (1, 5, 15, 30))
EXCERPT_CHARS: Final[int] = 500
# A UTF-8 character takes at most 4 bytes.
_EXCERPT_BYTES: Final[int] = EXCERPT_CHARS * 4
CHANGES_PER_READ: Final[int] = 500
SENDS_PER_RUN: Final[int] = 32
# A run keeps sending batches while some are due, for at most this long (the job allows 120 s).
DRAIN_SECONDS: Final[float] = 60.0
_CONCURRENT_SENDS: Final[int] = 4
_TIMEOUT: Final = httpx.Timeout(10.0)
# The whole send, however slowly a receiver drips its answer (httpx's timeout is per read).
SEND_SECONDS: Final[float] = 15.0
_USER_AGENT: Final[str] = "NotesMCP-Webhooks"
# The item fields a payload carries, the same names as the API's item.
_ITEM_FIELDS: Final = (
    "id", "title", "body", "is_task", "done", "done_at", "due_at", "snoozed_until", "project_id",
    "archived", "source", "external_url", "created_at", "updated_at",
)  # fmt: skip
_BOOLEANS: Final = frozenset({"is_task", "done", "archived"})


@dataclass(frozen=True, slots=True)
class SendResult:
    """One POST: ``failure`` is None when the receiver answered 2xx."""

    code: int | None
    excerpt: str
    duration_ms: int
    failure: str | None
    # Nothing left this server: what was to be sent changed while the send was prepared.
    called_off: bool = False


def secret_source(webhook_id: str) -> str:
    return f"{SECRET_SOURCE_PREFIX}{webhook_id}"


def signature(secret: str, body: bytes) -> str:
    """The ``X-NotesMCP-Signature`` value: ``sha256=`` and the hex HMAC of the body."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _item(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {f: bool(row[f]) if f in _BOOLEANS else row.get(f) for f in _ITEM_FIELDS}


def _payload(change: dict[str, Any], event: str, row: Mapping[str, Any] | None) -> dict[str, Any]:
    diff = json.loads(change["diff"]) if change["diff"] else None
    payload: dict[str, Any] = {
        "event": event,
        "delivery_id": new_ulid(),
        "occurred_at": change["at"],
        "actor": {"kind": actor_kind(change), "label": change["actor_label"]},
        "project_id": row["project_id"] if row else None,
        "item_id": change["item_id"],
        "item": _item(row),
    }
    if diff and "__created__" not in diff:
        payload["changes"] = diff
    return payload


def _record_payload(ctx: EventContext) -> dict[str, Any]:
    """A record event's payload; ``record`` holds the values as stored, and for a deleted record
    the ones it was deleted with."""
    shown, row = ctx.values["record"], ctx.row or {}
    data = (ctx.facts.record.data if ctx.facts.record else None) or {}
    payload: dict[str, Any] = {
        "event": ctx.event,
        "delivery_id": new_ulid(),
        "occurred_at": row["at"],
        "actor": {"kind": row["actor_kind"], "label": row["actor"]},
        "project_id": ctx.project_id,
        "record_id": ctx.record_id,
        "record": {
            "id": ctx.record_id,
            "type": shown["type"],
            "type_id": shown["type_id"],
            "title": shown["title"],
            "project_id": ctx.project_id,
            "archived": row["archived"],
            "fields": {name: data.get(name) for name in shown["fields"]},
        },
    }
    if ctx.facts.changes:
        payload["changes"] = dict(ctx.facts.changes)
    return payload


async def queue_events(
    cache: UnifiedCache, webhook: StoredWebhook, now: datetime, *, day: LocalDay
) -> int:
    """Queue the events after ``webhook``'s cursors that it asked for and that meet its
    conditions; returns how many."""
    from_records = webhook.record_cursor if wants_records(webhook.events) else None
    erase_mark = await cache.records.get_erase_mark()
    changes, records = await read_logs(cache, webhook.cursor, from_records, limit=CHANGES_PER_READ)
    if not changes and not records:
        return 0
    allowed: frozenset[str] | None = None
    if webhook.project_id is not None:
        tree = await cache.list_project_descendants([webhook.project_id])
        allowed = tree.get(webhook.project_id, frozenset())
    contexts = await contexts_for(
        cache, changes, records, wanted=webhook.events, day=day, classify=webhook_events
    )
    # A project filter needs the item: one deleted before it was queued has no project left.
    inside = [c for c in contexts if allowed is None or c.project_id in allowed]
    by_change = {int(c["id"]): c for c in changes}
    queued: list[tuple[str, str, str]] = []
    about: dict[str, str] = {}
    for ctx in await matching_contexts(cache, webhook.conditions, inside, day=day):
        payload = (
            _record_payload(ctx)
            if ctx.record_id is not None
            else _payload(by_change[ctx.change_id], ctx.event, ctx.row)
        )
        queued.append((payload["delivery_id"], ctx.event, json.dumps(payload)))
        if ctx.record_id is not None:
            about[payload["delivery_id"]] = ctx.record_id
    moved = await cache.add_webhook_attempts(
        webhook.id,
        read_from=webhook.cursor,
        read_to=int(changes[-1]["id"]) if changes else webhook.cursor,
        records=(webhook.record_cursor, int(records[-1]["id"])) if records else None,
        attempts=queued,
        at=now,
        revision=webhook.updated_at,
        about=about,
        erase_mark=erase_mark,
    )
    return len(queued) if moved else 0


async def send(
    url: str,
    secret: str,
    event: str,
    delivery_id: str,
    body: bytes,
    *,
    allow_private: bool,
    transport: httpx.AsyncBaseTransport | None = None,
    still: Callable[[], Awaitable[bool]] | None = None,
) -> SendResult:
    """POST ``body`` to ``url``, signed; a redirect is not followed and counts as a failure."""
    headers = {
        "Content-Type": "application/json",
        "X-NotesMCP-Event": event,
        "X-NotesMCP-Delivery": delivery_id,
        "X-NotesMCP-Signature": signature(secret, body),
    }
    return await send_request(
        "POST", url, headers, body, allow_private=allow_private, transport=transport, still=still
    )


async def send_request(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes,
    *,
    allow_private: bool,
    only_private: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
    still: Callable[[], Awaitable[bool]] | None = None,
) -> SendResult:
    """Send one request to a public address (pinned to the address checked), keeping only an
    excerpt of the answer; a redirect is not followed and counts as a failure. Webhooks and
    automations both send through here. ``only_private`` sends only to an address on this
    computer or its network (secrets over plain http): checked on the very address connected to,
    so a name that resolves differently since an earlier check cannot redirect the send.

    ``still`` is asked last, with everything prepared and nothing left to do but connect: a no
    calls the send off. An edit saved after that is too late for this one request."""
    started = time.monotonic()

    def done(code: int | None, excerpt: str, failure: str | None) -> SendResult:
        took = int((time.monotonic() - started) * 1000)
        return SendResult(code, excerpt[:EXCERPT_CHARS], took, failure)

    headers = {
        "User-Agent": _USER_AGENT,
        **headers,
        # Only an excerpt is kept and read, so a small compressed answer cannot grow while read.
        "Accept-Encoding": "identity",
    }
    try:
        target, host, port = check_url(url)
        address = await resolve_public(host, port, allow_private=allow_private or only_private)
        if only_private and not is_on_local_network(address):
            return done(
                None,
                "",
                "the receiver is not on this computer or its network: secrets go to it over "
                "https only",
            )
        async with (
            asyncio.timeout(SEND_SECONDS),
            httpx.AsyncClient(
                timeout=_TIMEOUT, follow_redirects=False, transport=transport
            ) as http,
        ):
            request = pinned_request(
                http, method, target, host, port, address, headers=headers, content=body
            )
            if still is not None and not await still():
                return SendResult(None, "", 0, None, called_off=True)
            response = await http.send(request, stream=True)
            try:
                text = await _excerpt(response)
            finally:
                await response.aclose()
    except ValidationError as exc:
        return done(None, "", exc.reason)
    except NotesMCPError as exc:
        return done(None, "", str(exc))
    except httpx.TimeoutException:
        return done(None, "", "the receiver did not answer within 10 seconds")
    except TimeoutError:
        return done(None, "", f"the receiver took over {SEND_SECONDS:.0f} seconds to answer")
    except httpx.HTTPError as exc:
        return done(None, "", f"could not reach the receiver ({type(exc).__name__})")
    if response.is_success:
        return done(response.status_code, text, None)
    if response.is_redirect:
        return done(
            response.status_code, text, f"redirects are not followed (HTTP {response.status_code})"
        )
    return done(response.status_code, text, f"the receiver answered HTTP {response.status_code}")


async def _excerpt(response: httpx.Response) -> str:
    """The start of the receiver's answer, read no further than an excerpt needs."""
    data = bytearray()
    async for chunk in response.aiter_bytes():
        data.extend(chunk)
        if len(data) >= _EXCERPT_BYTES:
            break
    return bytes(data[:_EXCERPT_BYTES]).decode(response.encoding or "utf-8", errors="replace")


def retry_at(attempt: StoredAttempt, now: datetime) -> datetime | None:
    """When to try again after ``attempt`` failed, or None when it has used every retry."""
    return now + RETRY_AFTER[attempt.attempt] if attempt.attempt < len(RETRY_AFTER) else None


async def _secret(credentials: CredentialStore, webhook_id: str) -> str | None:
    try:
        return await credentials.get(secret_source(webhook_id), SECRET_KEY)
    except NotesMCPError:
        logger.warning("webhook_secret_unreadable", extra={"webhook_id": webhook_id})
        return None


async def deliver_due(
    cache: UnifiedCache,
    credentials: CredentialStore,
    now: datetime,
    *,
    allow_private: bool,
    day: LocalDay,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """Queue new events for every enabled webhook and send the due ones, a batch at a time,
    until none is due or ``DRAIN_SECONDS`` pass; returns how many were delivered.

    A failed send is rescheduled after ``now``, so it is not due again in this run and the
    loop ends. Delivery is at least once, and after a retry not in log order.
    """
    started = time.monotonic()
    delivered = 0
    read_to: dict[str, tuple[int, int]] = {}
    while True:
        # Read again for each batch: the cursors have moved, and an edit counts from here on.
        webhooks = {w.id: w for w in await cache.list_webhooks()}
        before, read_to = read_to, {w.id: (w.cursor, w.record_cursor) for w in webhooks.values()}
        for webhook in webhooks.values():
            if not webhook.enabled:
                continue
            try:
                await queue_events(cache, webhook, now, day=day)
            except Exception:
                # One webhook's fault must not stop the others; its cursors stay where they were.
                logger.exception("webhook_queue_failed", extra={"webhook_id": webhook.id})
        due = await cache.list_due_webhook_attempts(now, limit=SENDS_PER_RUN)
        if not due:
            # A page may have held nothing to send with more behind it: go on while one moves.
            if read_to == before or time.monotonic() - started >= DRAIN_SECONDS:
                return delivered
            continue
        delivered += await _send_due(
            cache, credentials, due, now, allow_private=allow_private, transport=transport
        )
        if time.monotonic() - started >= DRAIN_SECONDS:
            return delivered


async def _send_due(
    cache: UnifiedCache,
    credentials: CredentialStore,
    due: list[StoredAttempt],
    now: datetime,
    *,
    allow_private: bool,
    transport: httpx.AsyncBaseTransport | None,
) -> int:
    """Send one batch of due attempts and record each; returns how many were delivered."""
    slots = asyncio.Semaphore(_CONCURRENT_SENDS)

    async def one(attempt: StoredAttempt) -> bool:
        async with slots:
            # As it is now, not when the batch was read: an edit since may have dropped this call
            # (erased values, a narrowed webhook), moved the address or turned the webhook off.
            webhook = await cache.get_webhook_to_send(attempt)
            if webhook is None:
                return False
            url = webhook.url

            async def still() -> bool:
                now_to = await cache.get_webhook_to_send(attempt)
                return now_to is not None and now_to.url == url

            secret = await _secret(credentials, webhook.id)
            result = (
                await send(
                    url,
                    secret,
                    attempt.event,
                    attempt.delivery_id,
                    attempt.payload.encode(),
                    allow_private=allow_private,
                    transport=transport,
                    still=still,
                )
                if secret is not None
                else SendResult(None, "", 0, "the signing secret could not be read")
            )
        if result.called_off:
            return False  # dropped by the edit, or waiting as it was for the next batch
        turned_off = await cache.record_webhook_attempt(
            attempt,
            code=result.code,
            excerpt=result.excerpt,
            duration_ms=result.duration_ms,
            at=now,
            retry_at=retry_at(attempt, now) if result.failure else None,
            failure=result.failure,
        )
        if result.failure:
            logger.info(
                "webhook_delivery_failed",
                extra={"webhook_id": webhook.id, "event": attempt.event, "error": result.failure},
            )
        if turned_off:
            logger.warning("webhook_disabled", extra={"webhook_id": webhook.id})
        return result.failure is None

    async def in_order(attempts: list[StoredAttempt]) -> int:
        return sum([await one(a) for a in attempts])

    # One webhook's deliveries go one after another, in log order; different webhooks overlap.
    queues: dict[str, list[StoredAttempt]] = {}
    for attempt in due:
        queues.setdefault(attempt.webhook_id, []).append(attempt)
    return sum(await gather_to_end(in_order(q) for q in queues.values()))


async def send_ping(
    credentials: CredentialStore,
    webhook: StoredWebhook,
    now: datetime,
    *,
    allow_private: bool,
    transport: httpx.AsyncBaseTransport | None = None,
) -> SendResult:
    """Send a ``ping`` event to ``webhook`` now; nothing is queued or retried."""
    secret = await _secret(credentials, webhook.id)
    if secret is None:
        return SendResult(None, "", 0, "the signing secret could not be read")
    delivery_id = new_ulid()
    body = json.dumps(
        {"event": "ping", "delivery_id": delivery_id, "occurred_at": now.isoformat(),
         "webhook_id": webhook.id}
    ).encode()  # fmt: skip
    return await send(
        webhook.url, secret, "ping", delivery_id, body,
        allow_private=allow_private, transport=transport,
    )  # fmt: skip


__all__ = [
    "RETRY_AFTER",
    "SECRET_KEY",
    "SendResult",
    "deliver_due",
    "queue_events",
    "retry_at",
    "secret_source",
    "send",
    "send_ping",
    "send_request",
    "signature",
]
