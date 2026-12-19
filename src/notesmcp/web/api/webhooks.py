"""Inbound webhook receiver: verify, dedupe, schedule a sync, publish an SSE event."""

from __future__ import annotations

from veloce import APIRouter, JSONResponse, Request, Response

from notesmcp.services import inbound_webhooks as service
from notesmcp.web.background import spawn_background
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import ErrorResponse, WebhookAckResponse

router = APIRouter(tags=["webhooks"])
# Providers hold these URLs, so they stay outside the API prefix.
root_routers = (router,)


@router.post(
    "/webhooks/{source}",
    responses={
        200: {"model": WebhookAckResponse, "description": "delivery accepted (or replay)"},
        400: {"model": ErrorResponse, "description": "signature verification failed"},
        413: {"model": ErrorResponse, "description": "body exceeds the webhook size limit"},
        503: {
            "model": ErrorResponse,
            "description": "source unconfigured or webhook secret missing",
        },
    },
)
async def webhook_receiver(
    request: Request,
    source: str,
    agg: Agg,
) -> Response:
    """Receive a provider webhook, verify it, schedule a sync, fan out an SSE event."""
    body = await request.body()
    try:
        outcome = await service.process_webhook(
            agg, source, headers=dict(request.headers.items()), body=body
        )
    except service.WebhookRefused as refused:
        return JSONResponse(
            {"code": refused.code, "message": str(refused), "details": refused.extra},
            status_code=refused.status,
        )
    if outcome.replay:
        # Acknowledge so the provider stops retrying.
        return JSONResponse(WebhookAckResponse(detail=outcome.detail, replay=True).model_dump())
    if outcome.triggered_sync:
        spawn_background(request.app, agg.sync_source(source, join_running=True))
        await agg.publish_event(
            {"type": "source_webhook", "source": source, "changed": outcome.changed_item_ids}
        )
    return JSONResponse(WebhookAckResponse(detail=outcome.detail).model_dump())


__all__ = ["router"]
