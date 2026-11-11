"""Inbound webhook receiver — verify, dedupe, schedule sync, publish SSE."""

from __future__ import annotations

import logging
from typing import Annotated, Final

from veloce import APIRouter, Depends, JSONResponse, Request, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.web.deps import get_aggregator
from notesmcp.web.guards import require_source
from notesmcp.web.routes.events import _spawn_bg
from notesmcp.web.schemas import ErrorResponse, OkDetailResponse

logger = logging.getLogger(__name__)

# Hard cap on webhook POST body size. Real issue/PR events sit well under
# 100 KB; 1 MiB leaves headroom for unusually large payloads while bounding
# the work a single sender can push through HMAC verification.
WEBHOOK_MAX_BODY_BYTES = 1_048_576

# In-memory de-dup for webhook delivery IDs — bounds accidental (client retry)
# and adversarial replays of captured HMAC-valid payloads. Dict-with-True-vals
# to lean on insertion-ordered semantics for an approximate LRU: when the size
# exceeds the cap we drop the OLDEST half rather than clear-all, so recent
# replays still get blocked. Personal-scale single-process; a multi-worker
# rollout should replace with a shared store (Redis, small SQLite table).
_WEBHOOK_DELIVERY_SEEN: dict[str, bool] = {}
_WEBHOOK_DELIVERY_CAP: Final[int] = 4096

router = APIRouter(tags=["webhooks"])


@router.post(
    "/webhooks/{source}",
    responses={
        200: {"model": OkDetailResponse, "description": "delivery accepted (or replay)"},
        400: {"model": ErrorResponse, "description": "signature verification failed"},
        413: {"model": ErrorResponse, "description": "body exceeds WEBHOOK_MAX_BODY_BYTES"},
        503: {
            "model": ErrorResponse,
            "description": "source unconfigured or webhook secret missing",
        },
    },
)
async def webhook_receiver(
    request: Request,
    source: str,
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
) -> Response:
    """Receive a provider webhook, verify it, schedule a sync, fan out an SSE event."""
    # Reject oversize BEFORE any DB/config work. Reads the body once (Veloce
    # buffers it anyway) and short-circuits if too big. Closes the
    # "unconfigured source can still soak up MiBs of body" window and returns
    # a stable 413 with a `limit` field the tests + clients rely on.
    body = await request.body()
    if len(body) > WEBHOOK_MAX_BODY_BYTES:
        return JSONResponse(
            {
                "code": "webhook_too_large",
                "message": f"body exceeds {WEBHOOK_MAX_BODY_BYTES} bytes",
                "limit": WEBHOOK_MAX_BODY_BYTES,
            },
            status_code=413,
        )
    require_source(agg, source)
    if not agg.is_configured(source):
        return JSONResponse(
            {"code": "source_unconfigured", "message": f"source {source!r} unconfigured"},
            status_code=503,
        )
    # If the provider declares a webhook_secret field, require it at receive
    # time. An unset secret would otherwise leave the endpoint unauthenticated
    # since signature verification short-circuits.
    provider = agg.get_source(source)
    if provider is not None and any(
        f.key == "webhook_secret" for f in provider.CREDENTIAL_SCHEMA.fields
    ):
        secret = await agg.resolve_credential(source, "webhook_secret")
        if not secret:
            return JSONResponse(
                {
                    "code": "webhook_secret_required",
                    "message": (
                        f"configure NOTESMCP_{source.upper()}_WEBHOOK_SECRET to enable "
                        "webhook signature verification"
                    ),
                    "details": {"source": source},
                },
                status_code=503,
            )
    headers = {k: v for k, v in request.headers.items()}
    # Replay protection: if the provider stamps a delivery id (GitHub's
    # X-GitHub-Delivery, Todoist's X-Todoist-Delivery-Id, etc.), de-dupe
    # against a rolling in-memory window so a captured request cannot be
    # re-fired to burn rate-limit or force redundant syncs.
    delivery_id = (
        headers.get("x-github-delivery")
        or headers.get("x-todoist-delivery-id")
        or headers.get("x-notion-delivery-id")
    )
    if delivery_id:
        key = f"{source}:{delivery_id}"
        if key in _WEBHOOK_DELIVERY_SEEN:
            return JSONResponse(
                {"code": "webhook_replay", "message": "delivery id already seen"},
                status_code=200,  # ack so provider stops retrying
            )
        _WEBHOOK_DELIVERY_SEEN[key] = True
        # Approximate LRU trim: at cap, drop the OLDEST half. Dict is
        # insertion-ordered on py3.7+ so `list(...)` gives us that order
        # cheaply. Preserves the most-recent half against replay while
        # bounding memory.
        if len(_WEBHOOK_DELIVERY_SEEN) > _WEBHOOK_DELIVERY_CAP:
            to_drop = len(_WEBHOOK_DELIVERY_SEEN) - (_WEBHOOK_DELIVERY_CAP // 2)
            for old_key in list(_WEBHOOK_DELIVERY_SEEN)[:to_drop]:
                _WEBHOOK_DELIVERY_SEEN.pop(old_key, None)
    result = await agg.handle_webhook_for(source, headers=headers, body=body)
    if not result["accepted"]:
        return JSONResponse(
            {"code": "webhook_rejected", "message": result["detail"]},
            status_code=400,
        )
    if result["triggered_sync"]:
        _spawn_bg(request.app, agg.sync_source(source))
        await agg.publish_event(
            {
                "type": "source_webhook",
                "source": source,
                "changed": result["changed_item_ids"],
            }
        )
    return JSONResponse(OkDetailResponse(detail=result["detail"]).model_dump())


__all__ = [
    "WEBHOOK_MAX_BODY_BYTES",
    "_WEBHOOK_DELIVERY_CAP",
    "_WEBHOOK_DELIVERY_SEEN",
    "router",
]
