"""Outbound webhooks as the Settings page manages them; sending lives in the aggregator.

Only a person's admin key may manage them: a webhook sends this server's changes to another
site, so an agent could use one to copy data out.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urlsplit

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.outbound_webhooks import (
    SECRET_KEY,
    SendResult,
    secret_source,
    send_ping,
)
from notesmcp.cache import StoredAttempt, StoredWebhook
from notesmcp.core.change_log import WEBHOOK_EVENTS, wants_records
from notesmcp.core.errors import NotFoundError, StaleWriteError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.security.public_url import NOT_PUBLIC, check_url, resolve_public
from notesmcp.security.scope import require_person
from notesmcp.services import rule_conditions

MAX_WEBHOOKS: Final[int] = 20
MAX_ATTEMPTS_SHOWN: Final[int] = 100
# A turned-off webhook holding more change-log rows than this is named on the Settings page.
HELD_NOTICE_ROWS: Final[int] = 10_000
_PRIVATE_HINT: Final[str] = (
    "That address is on this computer or its network. To send to a receiver you run yourself, "
    "start NotesMCP with NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1."
)


@dataclass(frozen=True, slots=True)
class WebhookView:
    id: str
    url: str
    host: str
    events: tuple[str, ...]
    project_id: str | None
    enabled: bool
    disabled_reason: str | None
    consecutive_failures: int
    last_delivered_at: str | None
    created_at: str
    # Change-log rows a turned-off webhook keeps from being pruned, when that is many.
    held_changes: int | None
    # Joined conditions (core.conditions), {} when every event is sent.
    conditions: dict[str, Any]


async def _view(agg: AggregatorService, hook: StoredWebhook) -> WebhookView:
    held = None
    if not hook.enabled:
        count = await agg.cache.count_changes_after(hook.cursor)
        if wants_records(hook.events):
            count += await agg.cache.records.count_record_events_after(hook.record_cursor)
        held = count if count > HELD_NOTICE_ROWS else None
    return WebhookView(
        id=hook.id,
        url=hook.url,
        host=urlsplit(hook.url).hostname or hook.url,
        events=hook.events,
        project_id=hook.project_id,
        enabled=hook.enabled,
        disabled_reason=hook.disabled_reason,
        consecutive_failures=hook.consecutive_failures,
        last_delivered_at=hook.last_delivered_at,
        created_at=hook.created_at,
        held_changes=held,
        conditions=hook.conditions,
    )


async def _checked_url(agg: AggregatorService, url: str) -> str:
    """``url`` trimmed, after the check a delivery makes, so a bad one is refused on save."""
    url = url.strip()
    _, host, port = check_url(url)
    try:
        await resolve_public(host, port, allow_private=agg.settings.webhooks_allow_private)
    except ValidationError as exc:
        reason = _PRIVATE_HINT if exc.reason == NOT_PUBLIC else exc.reason
        raise ValidationError(field="url", reason=reason) from exc
    except NotFoundError as exc:
        raise ValidationError(field="url", reason=f"{host} could not be found.") from exc
    return url


def _checked_events(events: list[str]) -> list[str]:
    unknown = sorted(set(events) - set(WEBHOOK_EVENTS))
    if unknown:
        raise ValidationError(field="events", reason=f"unknown events: {', '.join(unknown)}")
    if not events:
        raise ValidationError(field="events", reason="pick at least one event")
    return [e for e in WEBHOOK_EVENTS if e in events]


async def _checked_rules(agg: AggregatorService, raw: Any, events: list[str]) -> dict[str, Any]:
    return dict(await rule_conditions.checked(agg, raw, events=events, expression=False))


async def _checked_project(agg: AggregatorService, project_id: str | None) -> str | None:
    if project_id and await agg.cache.get_project_row(project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    return project_id or None


async def _webhook(agg: AggregatorService, webhook_id: str) -> StoredWebhook:
    hook = await agg.cache.get_webhook(webhook_id)
    if hook is None:
        raise NotFoundError(f"webhook {webhook_id} not found")
    return hook


def _new_secret() -> str:
    return "whsec_" + secrets.token_hex(24)


async def list_webhooks(agg: AggregatorService) -> list[WebhookView]:
    require_person("manage webhooks")
    return [await _view(agg, h) for h in await agg.cache.list_webhooks()]


async def create_webhook(
    agg: AggregatorService,
    *,
    url: str,
    events: list[str],
    project_id: str | None,
    conditions: Any = None,
) -> tuple[WebhookView, str]:
    """A new webhook and its signing secret, which is shown only now."""
    require_person("manage webhooks")
    url = await _checked_url(agg, url)
    chosen = _checked_events(events)
    rules = await _checked_rules(agg, conditions or {}, chosen)
    project = await _checked_project(agg, project_id)
    webhook_id, secret = new_ulid(), _new_secret()
    # The secret and the webhook land together: a locked credential store adds neither. The
    # limit is counted inside the same block, so two creates at once cannot both pass it.
    async with agg.cache.transaction():
        if len(await agg.cache.list_webhooks()) >= MAX_WEBHOOKS:
            raise ValidationError(field="url", reason=f"at most {MAX_WEBHOOKS} webhooks")
        await agg.credential_store.set(secret_source(webhook_id), SECRET_KEY, secret)
        hook = await agg.cache.add_webhook(
            webhook_id=webhook_id,
            url=url,
            events=chosen,
            project_id=project,
            conditions=rules,
            at=agg.clock(),
        )
    agg.webhook_enabled()
    return await _view(agg, hook), secret


async def update_webhook(
    agg: AggregatorService,
    webhook_id: str,
    *,
    url: str | None = None,
    events: list[str] | None = None,
    project_id: str | None = None,
    clear_project: bool = False,
    enabled: bool | None = None,
    conditions: Any = None,
) -> WebhookView:
    """Change what was given (``conditions`` as {} drops them); turning a webhook back on
    resumes from where it stopped."""
    require_person("manage webhooks")
    hook = await _webhook(agg, webhook_id)
    project = None if clear_project else hook.project_id
    if project_id is not None:
        project = await _checked_project(agg, project_id)
    chosen = _checked_events(events) if events is not None else list(hook.events)
    rules = hook.conditions
    if conditions is not None or events is not None:  # new events must be able to meet the rules
        rules = await _checked_rules(agg, rules if conditions is None else conditions, chosen)
    saved = await agg.cache.update_webhook(
        webhook_id,
        url=await _checked_url(agg, url) if url is not None else hook.url,
        events=chosen,
        conditions=rules,
        project_id=project,
        enabled=enabled,
        at=agg.clock(),
        seen=hook.updated_at,
    )
    if not saved:
        # What was not given came from ``hook``: another save since would be undone.
        now = await _webhook(agg, webhook_id)
        raise StaleWriteError(
            resource_id=webhook_id, current_updated_at=now.updated_at, kind="webhook"
        )
    if enabled and not hook.enabled:
        agg.webhook_enabled()
    return await _view(agg, await _webhook(agg, webhook_id))


async def delete_webhook(agg: AggregatorService, webhook_id: str) -> None:
    """The webhook, its call log and its secret; the change log it held can then be pruned."""
    require_person("manage webhooks")
    async with agg.cache.transaction():
        if not await agg.cache.delete_webhook(webhook_id):
            raise NotFoundError(f"webhook {webhook_id} not found")
        await agg.cache.delete_credentials(secret_source(webhook_id))


async def rotate_secret(agg: AggregatorService, webhook_id: str) -> tuple[WebhookView, str]:
    """A new signing secret, used from the next delivery on; shown only now."""
    require_person("manage webhooks")
    hook = await _webhook(agg, webhook_id)
    secret = _new_secret()
    await agg.credential_store.set(secret_source(webhook_id), SECRET_KEY, secret)
    return await _view(agg, hook), secret


async def send_test(agg: AggregatorService, webhook_id: str) -> SendResult:
    """Send a ``ping`` now and say how the receiver answered."""
    require_person("manage webhooks")
    hook = await _webhook(agg, webhook_id)
    return await send_ping(
        agg.credential_store,
        hook,
        agg.clock(),
        allow_private=agg.settings.webhooks_allow_private,
    )


async def list_attempts(agg: AggregatorService, webhook_id: str) -> list[StoredAttempt]:
    """The webhook's last 100 deliveries and tries, newest first."""
    require_person("manage webhooks")
    await _webhook(agg, webhook_id)
    return await agg.cache.list_webhook_attempts(webhook_id, limit=MAX_ATTEMPTS_SHOWN)


async def failure_counts(agg: AggregatorService) -> dict[str, int]:
    """Failures in a row per webhook id, for ``/metrics``."""
    return {h.id: h.consecutive_failures for h in await agg.cache.list_webhooks()}


__all__ = [
    "MAX_ATTEMPTS_SHOWN",
    "MAX_WEBHOOKS",
    "WebhookView",
    "create_webhook",
    "delete_webhook",
    "failure_counts",
    "list_attempts",
    "list_webhooks",
    "rotate_secret",
    "send_test",
    "update_webhook",
]
