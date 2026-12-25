"""Automation delivery: queue what each enabled automation matched, then send the due runs.

Each automation reads the change log after its cursor; its runs are rendered when queued (secrets
as markers) and the cursor moves in the same step, so a change is queued once. Past the burst
limit, the rest of a pass folds into one "and N more" run instead of flooding a chat. Sending
fills in the secrets, retries after 1, 5, 15 and 30 minutes, and keeps each automation's runs in
order. Delivery is at least once; ``X-NotesMCP-Delivery`` lets a receiver drop a repeat.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta
from typing import Final

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.outbound_webhooks import RETRY_AFTER, SendResult, send_request
from notesmcp.cache.automations import NewRun, StoredAutomation, StoredRun
from notesmcp.core.automation_events import trigger_label
from notesmcp.core.errors import NotesMCPError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.services import automation_channels as channels
from notesmcp.services.automations import Draft, matching, render_for

logger = logging.getLogger(__name__)

CHANGES_PER_READ: Final[int] = 500
SENDS_PER_RUN: Final[int] = 32
DRAIN_SECONDS: Final[float] = 60.0
_CONCURRENT_SENDS: Final[int] = 4


def _request_json(request: dict[str, object] | None, error: str | None) -> str:
    return json.dumps({"render_error": error} if error else request)


async def _folded(agg: AggregatorService, draft: Draft, count: int, events: list[str]) -> str:
    """One run standing for ``count`` events past the burst limit."""
    names = ", ".join(sorted({trigger_label(e).lower() for e in events}))
    message = f"…and {count} more ({names}) in the last minute, not sent one by one."
    values = {**channels.sample_context(agg, message), "message": message}
    try:
        request = await channels.render_request(agg, draft.channel, values)
    except ValidationError as exc:
        return _request_json(None, f"{exc.field}: {exc.reason}")
    return _request_json(request, None)


async def queue_runs(agg: AggregatorService, automation: StoredAutomation, now: datetime) -> int:
    """Queue the runs ``automation`` matched after its cursor; returns how many."""
    store = agg.cache.automations
    changes = await agg.cache.list_changes_after(automation.cursor, limit=CHANGES_PER_READ)
    if not changes:
        return 0
    channel = await store.get_channel(automation.channel_id)
    if channel is None:
        return 0
    draft = Draft(automation.events, automation.conditions, automation.message, channel)
    try:
        matched = await matching(agg, draft, changes)
    except ValidationError as exc:
        # A condition that cannot be evaluated: the pass stops here and is logged, never skipped.
        logger.warning("automation_condition_failed",
                       extra={"automation_id": automation.id, "error": exc.reason})  # fmt: skip
        return 0
    room = max(0, automation.per_minute - await store.count_runs_since(
        automation.id, now - timedelta(minutes=1)))  # fmt: skip
    runs: list[NewRun] = []
    for ctx in matched[:room]:
        rendered = await render_for(agg, draft, ctx)
        runs.append(NewRun(new_ulid(), ctx.event, ctx.item_id,
                           _request_json(rendered.request, rendered.error)))  # fmt: skip
    over = matched[room:]
    if over:
        folded = await _folded(agg, draft, len(over), [c.event for c in over])
        runs.append(NewRun(new_ulid(), "folded", None, folded))
    moved = await store.add_automation_runs(
        automation.id, channel.id,
        read_from=automation.cursor, read_to=int(changes[-1]["id"]), runs=runs, at=now,
    )  # fmt: skip
    return len(runs) if moved else 0


def retry_at(run: StoredRun, now: datetime) -> datetime | None:
    return now + RETRY_AFTER[run.attempt] if run.attempt < len(RETRY_AFTER) else None


async def send_run(agg: AggregatorService, run: StoredRun) -> SendResult:
    """Send one queued run with its channel's secrets put in."""
    stored = json.loads(run.request)
    if not isinstance(stored, dict) or "render_error" in stored:
        error = stored.get("render_error") if isinstance(stored, dict) else "no request"
        return SendResult(None, "", 0, f"the template could not be rendered: {error}")
    channel = await agg.cache.automations.get_channel(run.channel_id)
    if channel is None:
        return SendResult(None, "", 0, "the channel was removed")
    try:
        values = await channels.secret_values(agg, channel)
        method, url, headers, body = channels.built_request(stored, values, sign=channel.sign)
    except NotesMCPError as exc:
        reason = exc.reason if isinstance(exc, ValidationError) else str(exc)
        return SendResult(None, "", 0, reason)
    headers["X-NotesMCP-Delivery"] = run.delivery_id
    return await send_request(
        method, url, headers, body, allow_private=agg.settings.webhooks_allow_private
    )


async def _send_due(agg: AggregatorService, due: list[StoredRun], now: datetime) -> int:
    slots = asyncio.Semaphore(_CONCURRENT_SENDS)
    store = agg.cache.automations

    async def one(run: StoredRun) -> bool:
        async with slots:
            result = await send_run(agg, run)
        # A render error never improves on retry; a send that failed may.
        final = result.failure is not None and result.failure.startswith("the template")
        turned_off = await store.record_run(
            run, code=result.code, excerpt=result.excerpt, duration_ms=result.duration_ms,
            at=now, retry_at=None if final or not result.failure else retry_at(run, now),
            failure=result.failure,
        )  # fmt: skip
        if result.failure:
            logger.info("automation_run_failed", extra={"automation_id": run.automation_id,
                                                        "error": result.failure})  # fmt: skip
        if turned_off:
            logger.warning("automation_channel_disabled", extra={"channel_id": run.channel_id})
        return result.failure is None

    async def in_order(runs: list[StoredRun]) -> int:
        return sum([await one(r) for r in runs])

    queues: dict[str, list[StoredRun]] = {}
    for run in due:
        queues.setdefault(run.automation_id, []).append(run)
    return sum(await asyncio.gather(*(in_order(q) for q in queues.values())))


async def deliver_due(agg: AggregatorService, now: datetime) -> int:
    """Queue new runs for every enabled automation and send the due ones, a batch at a time, until
    none is due or ``DRAIN_SECONDS`` pass; returns how many were delivered."""
    started = time.monotonic()
    delivered = 0
    while True:
        for automation in await agg.cache.automations.list_automations():
            if automation.enabled:
                await queue_runs(agg, automation, now)
        due = await agg.cache.automations.list_due_runs(now, limit=SENDS_PER_RUN)
        if not due:
            return delivered
        delivered += await _send_due(agg, due, now)
        if time.monotonic() - started >= DRAIN_SECONDS:
            return delivered


__all__ = ["deliver_due", "queue_runs", "retry_at", "send_run"]
