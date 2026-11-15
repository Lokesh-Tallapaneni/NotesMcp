"""Inbound webhook handling: size limit, source checks, replay protection and verification."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from notesmcp.aggregator import AggregatorService
from notesmcp.services.guards import require_source

# Real issue/PR events sit well under 100 KB; 1 MiB bounds the work one sender can push through
# HMAC verification.
WEBHOOK_MAX_BODY_BYTES: Final[int] = 1_048_576

# Approximate LRU of delivery ids: at the cap the OLDEST half is dropped, so recent replays are
# still blocked. Single-process by design; a multi-worker rollout needs a shared store.
DELIVERY_CAP: Final[int] = 4096
_DELIVERIES_SEEN: dict[str, bool] = {}

_DELIVERY_HEADERS = ("x-github-delivery", "x-todoist-delivery-id", "x-notion-delivery-id")


class WebhookRefused(Exception):
    """The delivery cannot be processed; carries the wire code, message and HTTP status."""

    def __init__(
        self, code: str, message: str, status: int, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra or {}


@dataclass(frozen=True, slots=True)
class WebhookOutcome:
    """What a verified delivery did."""

    detail: str
    replay: bool = False
    triggered_sync: bool = False
    changed_item_ids: list[str] = field(default_factory=list)


def remember_delivery(source: str, delivery_id: str) -> bool:
    """Record a delivery id; True when it was already seen (a replay)."""
    key = f"{source}:{delivery_id}"
    if key in _DELIVERIES_SEEN:
        return True
    _DELIVERIES_SEEN[key] = True
    if len(_DELIVERIES_SEEN) > DELIVERY_CAP:
        to_drop = len(_DELIVERIES_SEEN) - (DELIVERY_CAP // 2)
        for old_key in list(_DELIVERIES_SEEN)[:to_drop]:
            _DELIVERIES_SEEN.pop(old_key, None)
    return False


def delivery_seen(source: str, delivery_id: str) -> bool:
    """Whether this delivery id was already accepted; records nothing."""
    return f"{source}:{delivery_id}" in _DELIVERIES_SEEN


def _delivery_id(headers: Mapping[str, str]) -> str | None:
    return next((headers[h] for h in _DELIVERY_HEADERS if headers.get(h)), None)


async def _require_secret_when_declared(agg: AggregatorService, source: str) -> None:
    """A provider that declares a webhook secret must have one, or the endpoint is open."""
    provider = agg.get_source(source)
    declares = provider is not None and any(
        f.key == "webhook_secret" for f in provider.CREDENTIAL_SCHEMA.fields
    )
    if declares and not await agg.resolve_credential(source, "webhook_secret"):
        raise WebhookRefused(
            "webhook_secret_required",
            f"configure NOTESMCP_{source.upper()}_WEBHOOK_SECRET to enable "
            "webhook signature verification",
            503,
            {"details": {"source": source}},
        )


async def process_webhook(
    agg: AggregatorService, source: str, *, headers: Mapping[str, str], body: bytes
) -> WebhookOutcome:
    """Validate a delivery and hand it to the source; raises ``WebhookRefused`` when rejected."""
    if len(body) > WEBHOOK_MAX_BODY_BYTES:
        raise WebhookRefused(
            "webhook_too_large",
            f"body exceeds {WEBHOOK_MAX_BODY_BYTES} bytes",
            413,
            {"limit": WEBHOOK_MAX_BODY_BYTES},
        )
    require_source(agg, source)
    if not agg.is_configured(source):
        raise WebhookRefused("source_unconfigured", f"source {source!r} unconfigured", 503)
    await _require_secret_when_declared(agg, source)
    delivery_id = _delivery_id(headers)
    if delivery_id and delivery_seen(source, delivery_id):
        return WebhookOutcome(detail="delivery id already seen", replay=True)
    result = await agg.handle_webhook_for(source, headers=dict(headers), body=body)
    if not result["accepted"]:
        raise WebhookRefused("webhook_rejected", result["detail"], 400)
    # Only a delivery the source accepted (signature checked) is remembered, so a forged request
    # carrying a guessed id cannot make the real delivery look like a replay.
    if delivery_id:
        remember_delivery(source, delivery_id)
    return WebhookOutcome(
        detail=result["detail"],
        triggered_sync=bool(result["triggered_sync"]),
        changed_item_ids=list(result["changed_item_ids"]),
    )
