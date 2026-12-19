"""Inbound webhook handling: size limit, source checks, replay protection and verification."""

from __future__ import annotations

import asyncio
import hashlib
import weakref
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar, Final

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import NotesMCPError
from notesmcp.registry import WebhookSpec, lookup
from notesmcp.services.guards import require_source

# Real issue/PR events sit well under 100 KB; 1 MiB bounds the work one sender can push through
# HMAC verification.
WEBHOOK_MAX_BODY_BYTES: Final[int] = limits.MAX_WEBHOOK_BODY_BYTES

# How long an accepted delivery id is remembered (in the database, so a restart keeps it).
# Providers redeliver within hours to a few days; a replay older than this is processed again.
DELIVERY_TTL: Final[timedelta] = timedelta(days=7)

# One lock per (source, delivery id) in flight; an entry disappears once no request holds it.
_delivery_locks: weakref.WeakValueDictionary[tuple[str, str], asyncio.Lock] = (
    weakref.WeakValueDictionary()
)


class WebhookRefused(NotesMCPError):
    """The source did not accept the delivery; ``extra`` is the body's ``details``."""

    code: ClassVar[str] = "webhook_rejected"
    status: ClassVar[int] = 400

    def __init__(self, message: str, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.extra = extra or {}

    def details(self) -> dict[str, Any]:
        return dict(self.extra)


class WebhookTooLarge(WebhookRefused):
    """The delivery body is over the size limit."""

    code: ClassVar[str] = "webhook_too_large"
    status: ClassVar[int] = 413


class WebhookSourceUnconfigured(WebhookRefused):
    """The source the delivery names is not configured."""

    code: ClassVar[str] = "source_unconfigured"
    status: ClassVar[int] = 503


class WebhookSecretRequired(WebhookRefused):
    """The source declares a webhook secret and none is set."""

    code: ClassVar[str] = "webhook_secret_required"
    status: ClassVar[int] = 503


@dataclass(frozen=True, slots=True)
class WebhookOutcome:
    """What a verified delivery did."""

    detail: str
    replay: bool = False
    triggered_sync: bool = False
    changed_item_ids: list[str] = field(default_factory=list)


async def remember_delivery(agg: AggregatorService, source: str, delivery_id: str) -> None:
    """Record an accepted delivery id."""
    now = datetime.now(UTC)
    await agg.cache.record_webhook_delivery(
        source=source, delivery_id=delivery_id, now=now, expire_before=now - DELIVERY_TTL
    )


async def delivery_seen(agg: AggregatorService, source: str, delivery_id: str) -> bool:
    """Whether this delivery id was accepted within the replay window; records nothing."""
    return await agg.cache.has_webhook_delivery(
        source=source, delivery_id=delivery_id, not_before=datetime.now(UTC) - DELIVERY_TTL
    )


def _webhook_spec(source: str) -> WebhookSpec | None:
    return lookup.get(source).webhook if lookup.is_registered(source) else None


def _delivery_id(source: str, headers: Mapping[str, str]) -> str | None:
    spec = _webhook_spec(source)
    return (headers.get(spec.delivery_header) or None) if spec is not None else None


async def _require_secret_when_declared(agg: AggregatorService, source: str) -> None:
    """A provider that declares a webhook secret must have one, or the endpoint is open."""
    spec = _webhook_spec(source)
    if spec is None or await agg.resolve_credential(source, spec.secret_field):
        return
    env_var = next(
        f.env_var for f in lookup.get(source).credentials.fields if f.key == spec.secret_field
    )
    raise WebhookSecretRequired(
        f"configure {env_var} to enable webhook signature verification",
        {"source": source},
    )


async def process_webhook(
    agg: AggregatorService, source: str, *, headers: Mapping[str, str], body: bytes
) -> WebhookOutcome:
    """Validate a delivery and hand it to the source; raises ``WebhookRefused`` when rejected."""
    if len(body) > WEBHOOK_MAX_BODY_BYTES:
        raise WebhookTooLarge(
            f"body exceeds {WEBHOOK_MAX_BODY_BYTES} bytes",
            {"limit_bytes": WEBHOOK_MAX_BODY_BYTES},
        )
    require_source(agg, source)
    if not agg.is_configured(source):
        raise WebhookSourceUnconfigured(f"source {source!r} unconfigured")
    await _require_secret_when_declared(agg, source)
    # The signature covers only the body and the delivery id is the sender's, so the body's own
    # hash is remembered too: a captured body sent again under a new or missing id is a replay.
    keys = [f"sha256:{hashlib.sha256(body).hexdigest()}"]
    if delivery_id := _delivery_id(source, headers):
        keys.append(delivery_id)
    lock = _delivery_locks.setdefault((source, keys[0]), asyncio.Lock())
    async with lock:
        for key in keys:
            if await delivery_seen(agg, source, key):
                return WebhookOutcome(detail="delivery already seen", replay=True)
        return await _handle(agg, source, headers, body, keys)


async def _handle(
    agg: AggregatorService,
    source: str,
    headers: Mapping[str, str],
    body: bytes,
    keys: list[str],
) -> WebhookOutcome:
    result = await agg.handle_webhook_for(source, headers=dict(headers), body=body)
    if not result["accepted"]:
        raise WebhookRefused(result["detail"])
    # Only a delivery the source accepted (signature checked) is remembered, so a forged request
    # carrying a guessed id cannot make the real delivery look like a replay.
    for key in keys:
        await remember_delivery(agg, source, key)
    return WebhookOutcome(
        detail=result["detail"],
        triggered_sync=bool(result["triggered_sync"]),
        changed_item_ids=list(result["changed_item_ids"]),
    )
