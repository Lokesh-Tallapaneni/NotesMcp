"""Outbound webhooks, managed on the Settings page by a person's admin key (HTTP only)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body

from notesmcp.core.change_log import WEBHOOK_EVENTS
from notesmcp.services import outbound_webhooks as service
from notesmcp.services.outbound_webhooks import WebhookView
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import Agg, Flag, needs_person, needs_scope, read_flag
from notesmcp.web.schemas import (
    WebhookAttemptResponse,
    WebhookAttemptsResponse,
    WebhookResponse,
    WebhookSecretResponse,
    WebhooksResponse,
    WebhookTestResponse,
)

router = APIRouter(prefix="/webhooks/outbound", tags=["webhooks"])


def _webhook(view: WebhookView) -> WebhookResponse:
    return WebhookResponse(
        id=view.id,
        url=view.url,
        host=view.host,
        events=list(view.events),
        project_id=view.project_id,
        enabled=view.enabled,
        disabled_reason=view.disabled_reason,
        consecutive_failures=view.consecutive_failures,
        last_delivered_at=view.last_delivered_at,
        created_at=view.created_at,
        held_changes=view.held_changes,
        conditions=view.conditions,
    )


@router.get("", dependencies=[needs_scope("admin"), needs_person("manage webhooks")])
async def settings_webhooks_list(agg: Agg) -> WebhooksResponse:
    """Every webhook (at most 20), with the events one can ask for."""
    views = await service.list_webhooks(agg)
    return WebhooksResponse(
        items=[_webhook(v) for v in views],
        next_cursor=None,
        limit=service.MAX_WEBHOOKS,
        total=len(views),
        events=list(WEBHOOK_EVENTS),
        allow_private=agg.settings.webhooks_allow_private,
    )


@router.post("", dependencies=[needs_scope("admin"), needs_person("manage webhooks")])
async def settings_webhooks_create(
    agg: Agg,
    url: Annotated[str, Body(embed=True)],
    events: Annotated[list[str], Body(embed=True)],
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    conditions: Annotated[dict[str, Any] | None, Body(None, embed=True)] = None,
) -> WebhookSecretResponse:
    """Add a webhook; its signing secret is in this answer only. ``conditions``: groups of rules
    an event must meet, as an automation's (without the expression)."""
    view, secret = await service.create_webhook(
        agg, url=url, events=events, project_id=project_id, conditions=conditions
    )
    answer_created()
    return WebhookSecretResponse(webhook=_webhook(view), secret=secret)


@router.patch("/{webhook_id}", dependencies=[needs_scope("admin"), needs_person("manage webhooks")])
async def settings_webhooks_update(
    agg: Agg,
    webhook_id: str,
    url: Annotated[str | None, Body(None, embed=True)] = None,
    events: Annotated[list[str] | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    all_projects: Annotated[Flag, Body(embed=True)] = False,
    enabled: Annotated[Flag, Body(None, embed=True)] = None,
    conditions: Annotated[dict[str, Any] | None, Body(None, embed=True)] = None,
) -> WebhookResponse:
    """Change the address, events, project (``all_projects`` drops it) or conditions ({} drops
    them), or turn it on or off.

    Turned back on, it sends everything that happened while it was off.
    """
    view = await service.update_webhook(
        agg,
        webhook_id,
        url=url,
        events=events,
        project_id=project_id,
        clear_project=read_flag(all_projects, "all_projects", default=False),
        enabled=enabled,
        conditions=conditions,
    )
    return _webhook(view)


@router.delete(
    "/{webhook_id}",
    dependencies=[needs_scope("admin"), needs_person("manage webhooks")],
    status_code=204,
)
async def settings_webhooks_delete(agg: Agg, webhook_id: str) -> None:
    """Remove the webhook, its call log and its secret."""
    await service.delete_webhook(agg, webhook_id)


@router.post(
    "/{webhook_id}/secret", dependencies=[needs_scope("admin"), needs_person("manage webhooks")]
)
async def settings_webhooks_rotate_secret(agg: Agg, webhook_id: str) -> WebhookSecretResponse:
    """A new signing secret, used from the next delivery on; shown in this answer only."""
    view, secret = await service.rotate_secret(agg, webhook_id)
    return WebhookSecretResponse(webhook=_webhook(view), secret=secret)


@router.post(
    "/{webhook_id}/test", dependencies=[needs_scope("admin"), needs_person("manage webhooks")]
)
async def settings_webhooks_test(agg: Agg, webhook_id: str) -> WebhookTestResponse:
    """Send a ``ping`` event now and say how the receiver answered."""
    result = await service.send_test(agg, webhook_id)
    return WebhookTestResponse(
        ok=result.failure is None,
        status_code=result.code,
        failure=result.failure,
        response_excerpt=result.excerpt,
        duration_ms=result.duration_ms,
    )


@router.get(
    "/{webhook_id}/attempts", dependencies=[needs_scope("admin"), needs_person("manage webhooks")]
)
async def settings_webhooks_attempts(agg: Agg, webhook_id: str) -> WebhookAttemptsResponse:
    """The last 100 deliveries and tries, newest first."""
    attempts = await service.list_attempts(agg, webhook_id)
    return WebhookAttemptsResponse(
        next_cursor=None,
        limit=service.MAX_ATTEMPTS_SHOWN,
        items=[
            WebhookAttemptResponse(
                id=a.id,
                delivery_id=a.delivery_id,
                event=a.event,
                status=a.status,
                attempts=a.attempt,
                status_code=a.response_code,
                response_excerpt=a.response_excerpt,
                duration_ms=a.duration_ms,
                at=a.at,
                next_at=a.next_at,
            )
            for a in attempts
        ],
    )


__all__ = ["router"]
