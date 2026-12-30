"""Automation delivery: queue what each enabled automation matched, then send the due runs.

Each automation reads the change log after its cursor and, when it asks for record events, the
record event log after a second one; its runs are rendered when queued (secrets as markers with a
mark of their own) and both cursors move in the same step, so a change is queued
once. Past the burst limit the rest folds into one "and N more" run per minute, which grows while
it waits and is rendered when it is sent. Sending fills in the secrets and retries after 1, 5, 15
and 30 minutes; while one run waits for a retry its automation's later runs wait too, so one
automation's messages arrive in the order their events happened. Delivery is at least once:
``X-NotesMCP-Delivery`` lets a receiver drop a repeat.

What fails the automation itself (a condition that cannot be evaluated, a template that cannot be
rendered, a secret since removed) never counts against its channel, which other automations share:
a condition that fails turns its automation off with the reason, and a run that cannot be built is
recorded as failed and not retried. While a channel is off nothing is queued for it, so turning it
back on never sends a backlog.

An automation that asks an agent queues agent runs instead, which start apart from this job
(``automation_agent_runs``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.event_context import EventContext, read_logs
from notesmcp.aggregator.outbound_webhooks import RETRY_AFTER, SendResult, send_request
from notesmcp.cache.automations import (
    AgentAction,
    NewRun,
    StoredAutomation,
    StoredChannel,
    StoredRun,
)
from notesmcp.core.automation_events import trigger_label
from notesmcp.core.change_log import wants_records
from notesmcp.core.errors import NotesMCPError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.core.waiting import gather_to_end
from notesmcp.services import automation_agent_runs as agent_runs
from notesmcp.services import automation_channels as channels
from notesmcp.services.automations import Draft, matching, render_for

logger = logging.getLogger(__name__)

CHANGES_PER_READ: Final[int] = 500
SENDS_PER_RUN: Final[int] = 32
# One automation's runs go one after another; this many per batch keeps one slow receiver from
# holding the batch (each send may take 15 s) past the job's time.
SENDS_PER_AUTOMATION: Final[int] = 3
DRAIN_SECONDS: Final[float] = 60.0
_CONCURRENT_SENDS: Final[int] = 4
_MINUTE: Final = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Outcome:
    """One try: the receiver's answer, and whether a failure is the channel's (it may be retried
    and counts toward turning the channel off) or the run's own (final, never counted)."""

    result: SendResult
    channel_failed: bool


def _request_json(request: Mapping[str, Any] | None, error: str | None) -> str:
    return json.dumps({"render_error": error} if error else request)


def _fold_json(count: int, events: set[str], channel: str) -> str:
    return json.dumps({"fold": {"count": count, "events": sorted(events)}, "channel": channel})


async def _fold(
    agg: AggregatorService, automation: StoredAutomation, channel: StoredChannel, over: list[str],
    now: datetime,
) -> tuple[list[NewRun], tuple[int, str] | None]:  # fmt: skip
    """The run that stands for ``over`` (events past the burst limit): the open fold of this
    minute grown, or a new one, which waits for the end of the minute after a fold already sent."""
    latest = await agg.cache.automations.get_latest_fold(automation.id, now - _MINUTE)
    digest = channels.channel_digest(channel)
    open_fold = latest is not None and latest.status == "pending" and latest.attempt == 0
    same = latest is not None and latest.channel_id == channel.id
    if (
        latest is not None
        and open_fold
        and same
        and json.loads(latest.request)["channel"] == digest
    ):
        stored = json.loads(latest.request)
        fold = stored["fold"]
        # It keeps the channel it was first queued for: a changed channel refuses it at send.
        grown = _fold_json(fold["count"] + len(over), {*fold["events"], *over}, stored["channel"])
        return [], (latest.id, grown)
    start = now if latest is None else datetime.fromisoformat(latest.queued_at) + _MINUTE
    run = NewRun(new_ulid(), "folded", None, _fold_json(len(over), set(over), digest),
                 next_at=start)  # fmt: skip
    return [run], None


async def _matching_or_off(
    agg: AggregatorService, automation: StoredAutomation, draft: Draft,
    changes: Sequence[Mapping[str, Any]], records: Sequence[Mapping[str, Any]], now: datetime,
) -> list[EventContext] | None:  # fmt: skip
    """The matching events; None after turning off an automation that cannot be checked."""
    try:
        return await matching(agg, draft, changes, records)
    except ValidationError as exc:
        reason = f"The condition could not be checked: {exc.reason}"
        await agg.cache.automations.mark_automation_failed(
            automation.id, reason, at=now.isoformat(), revision=automation.updated_at
        )
        logger.warning("automation_condition_failed",
                       extra={"automation_id": automation.id, "error": exc.reason})  # fmt: skip
        return None


async def _queue_agent_runs(
    agg: AggregatorService, automation: StoredAutomation, action: AgentAction, now: datetime
) -> int:
    """Queue a run per matching event for the automation's agent, moving the cursors in the same
    block. With many runs not started it reads nothing: the log keeps what follows."""
    cache = agg.cache
    if await cache.automation_agents.count_unstarted(automation.id) >= agent_runs.MAX_UNSTARTED:
        return 0
    agent = await cache.agents.get_managed_agent(action.agent_id)
    if agent is None:
        await cache.automations.mark_automation_failed(
            automation.id, agent_runs.AGENT_DELETED.format(name=action.agent_name),
            at=now.isoformat(), revision=automation.updated_at,
        )  # fmt: skip
        return 0
    from_records = automation.record_cursor if wants_records(automation.events) else None
    erase_mark = await cache.records.get_erase_mark()
    changes, records = await read_logs(
        cache, automation.cursor, from_records, limit=CHANGES_PER_READ
    )
    if not changes and not records:
        return 0
    draft = Draft(automation.events, automation.conditions, automation.message, None, action)
    kept, kept_records = await agent_runs.without_run_changes(cache, changes, records)
    matched = await _matching_or_off(agg, automation, draft, kept, kept_records, now)
    if matched is None:
        return 0
    runs = []
    for ctx in matched:
        rendered = await render_for(agg, draft, ctx)
        runs.append(
            agent_runs.new_run(automation, action, agent, ctx, rendered.message, rendered.error)
        )
    async with cache.transaction():
        moved = await cache.automations.add_automation_runs(
            automation.id, None,
            read_from=automation.cursor,
            read_to=int(changes[-1]["id"]) if changes else automation.cursor,
            runs=[], at=now, revision=automation.updated_at,
            records=(automation.record_cursor, int(records[-1]["id"])) if records else None,
            erase_mark=erase_mark,
        )  # fmt: skip
        if not moved:
            return 0
        # An item deleted for good while its prompt was written leaves nothing behind.
        kept_items = {str(r["id"]) for r in await cache.get_item_rows_by_ids(
            sorted({r.item_id for r in runs if r.item_id}))}  # fmt: skip
        runs = [
            r
            for r in runs
            if r.item_id is None or r.event == "item.deleted" or r.item_id in kept_items
        ]
        await cache.automation_agents.add_agent_runs(runs, at=now)
        for run in runs:
            tell = {"automation": automation.name, "title": run.title}
            await agent_runs.announce(
                agg, run.id, automation.id, run.status, **(tell if run.status == "waiting" else {})
            )
    return len(runs)


async def queue_runs(agg: AggregatorService, automation: StoredAutomation, now: datetime) -> int:
    """Queue the runs ``automation`` matched after its cursors; returns how many."""
    if automation.agent is not None:
        return await _queue_agent_runs(agg, automation, automation.agent, now)
    store = agg.cache.automations
    from_records = automation.record_cursor if wants_records(automation.events) else None
    erase_mark = await agg.cache.records.get_erase_mark()
    changes, records = await read_logs(
        agg.cache, automation.cursor, from_records, limit=CHANGES_PER_READ
    )
    if not changes and not records:
        return 0
    channel = await store.get_channel(automation.channel_id or "")
    if channel is None:
        return 0
    read_to = int(changes[-1]["id"]) if changes else automation.cursor
    records_read = (automation.record_cursor, int(records[-1]["id"])) if records else None
    if not channel.enabled:
        # Nothing waits for a channel that is off: turning it on sends from then on.
        await store.add_automation_runs(automation.id, channel.id, read_from=automation.cursor,
                                        read_to=read_to, runs=[], at=now,
                                        revision=automation.updated_at,
                                        records=records_read, erase_mark=erase_mark)  # fmt: skip
        return 0
    draft = Draft(automation.events, automation.conditions, automation.message, channel)
    matched = await _matching_or_off(agg, automation, draft, changes, records, now)
    if matched is None:
        return 0
    room = max(
        0, automation.per_minute - await store.count_runs_since(automation.id, now - _MINUTE)
    )
    runs: list[NewRun] = []
    for ctx in matched[:room]:
        rendered = await render_for(agg, draft, ctx)
        runs.append(NewRun(new_ulid(), ctx.event, ctx.item_id,
                           _request_json(rendered.request, rendered.error),
                           record_id=ctx.record_id))  # fmt: skip
    grow = None
    if over := [c.event for c in matched[room:]]:
        folded, grow = await _fold(agg, automation, channel, over, now)
        runs.extend(folded)
    moved = await store.add_automation_runs(
        automation.id, channel.id,
        read_from=automation.cursor, read_to=read_to, runs=runs, at=now, grow=grow,
        revision=automation.updated_at, records=records_read, erase_mark=erase_mark,
    )  # fmt: skip
    return len(runs) if moved else 0


def retry_at(run: StoredRun, now: datetime) -> datetime | None:
    return now + RETRY_AFTER[run.attempt] if run.attempt < len(RETRY_AFTER) else None


def _own_failure(reason: str) -> Outcome:
    return Outcome(SendResult(None, "", 0, reason), channel_failed=False)


async def send_run(agg: AggregatorService, run: StoredRun) -> Outcome:
    """Send one queued run with its channel's secrets put in."""
    stored = json.loads(run.request)
    if not isinstance(stored, dict) or "render_error" in stored:
        error = stored.get("render_error") if isinstance(stored, dict) else "no request"
        return _own_failure(f"the template could not be rendered: {error}")
    channel = await agg.cache.automations.get_channel(run.channel_id)
    if channel is None:
        return _own_failure("the channel was removed")
    if stored.get("channel") != channels.channel_digest(channel):
        # Never the channel's secrets (maybe replaced) on a request it no longer makes.
        return _own_failure("the channel's address or request changed after this was queued")
    try:
        if "fold" in stored:
            count, events = stored["fold"]["count"], stored["fold"]["events"]
            names = ", ".join(trigger_label(e).lower() for e in events)
            message = f"…and {count} more ({names}) in the last minute, not sent one by one."
            stored = await channels.render_request(
                agg, channel, channels.folded_context(agg, message, count)
            )
        values = await channels.coherent_secrets(agg, channel)
        method, url, headers, body = channels.built_request(stored, values, sign=channel.sign)
        only_private = await channels.check_tls(agg, channel, url)  # on the filled address
    except NotesMCPError as exc:
        reason = exc.reason if isinstance(exc, ValidationError) else str(exc)
        return _own_failure(f"the request could not be built: {reason}")
    headers["X-NotesMCP-Delivery"] = run.delivery_id
    result = await send_request(
        method, url, headers, body, allow_private=agg.settings.webhooks_allow_private,
        only_private=only_private,
        still=lambda: agg.cache.automations.is_run_to_send(run),
    )  # fmt: skip
    # A secret the receiver echoed back is never stored in the history.
    clean = replace(result, excerpt=channels.scrubbed(result.excerpt, values) or "",
                    failure=channels.scrubbed(result.failure, values))  # fmt: skip
    return Outcome(clean, channel_failed=True)


async def _send_due(agg: AggregatorService, due: list[StoredRun], deadline: float) -> int:
    slots = asyncio.Semaphore(_CONCURRENT_SENDS)
    store = agg.cache.automations

    async def one(run: StoredRun) -> tuple[bool, bool]:
        """Send ``run``: whether it was delivered, and whether its automation's later runs may go
        now (not while it waits for a retry). A run whose turn comes after the drain's deadline,
        or whose automation or channel was turned off meanwhile, stays pending untouched."""
        async with slots:
            if time.monotonic() > deadline or not await store.is_run_to_send(run):
                return False, False
            outcome = await send_run(agg, run)
        if outcome.result.called_off:
            return False, False
        result, now = outcome.result, agg.clock()
        retry = retry_at(run, now) if result.failure and outcome.channel_failed else None
        turned_off = await store.record_run(
            run, code=result.code, excerpt=result.excerpt, duration_ms=result.duration_ms,
            at=now, retry_at=retry, failure=result.failure, channel_failed=outcome.channel_failed,
        )  # fmt: skip
        if result.failure:
            logger.info("automation_run_failed", extra={"automation_id": run.automation_id,
                                                        "error": result.failure})  # fmt: skip
        if turned_off:
            logger.warning("automation_channel_disabled", extra={"channel_id": run.channel_id})
        return result.failure is None, retry is None

    async def in_order(runs: list[StoredRun]) -> int:
        delivered = 0
        for run in runs[:SENDS_PER_AUTOMATION]:
            ok, go_on = await one(run)
            delivered += ok
            if not go_on:
                break  # the rest wait behind the retry, in order
        return delivered

    queues: dict[str, list[StoredRun]] = {}
    for run in due:
        queues.setdefault(run.automation_id, []).append(run)
    return sum(await gather_to_end(in_order(q) for q in queues.values()))


async def _queue_all(agg: AggregatorService, now: datetime) -> dict[str, tuple[int, int]]:
    """Queue what every enabled automation matched; answers where each one's cursors were."""
    found = await agg.cache.automations.list_automations()
    for automation in found:
        if not automation.enabled:
            continue
        try:
            await queue_runs(agg, automation, now)
        except Exception:
            # One automation's fault must not stop the others; it is logged with its id.
            logger.exception("automation_queue_failed", extra={"automation_id": automation.id})
    return {a.id: (a.cursor, a.record_cursor) for a in found}


async def deliver_due(agg: AggregatorService, now: datetime) -> int:
    """Queue new runs for every enabled automation and send the due ones, a batch at a time, until
    none is due or ``DRAIN_SECONDS`` pass; returns how many were delivered."""
    started = time.monotonic()
    handled = 0
    read_to: dict[str, tuple[int, int]] = {}
    while True:
        before, read_to = read_to, await _queue_all(agg, now)
        due = await agg.cache.automations.list_due_runs(now, limit=SENDS_PER_RUN)
        if not due:
            # A page may have held nothing to send with more behind it: go on while one moves.
            if read_to == before or time.monotonic() - started >= DRAIN_SECONDS:
                return handled
            continue
        handled += await _send_due(agg, due, started + DRAIN_SECONDS)
        if time.monotonic() - started >= DRAIN_SECONDS:
            return handled
        now = agg.clock()


__all__ = ["Outcome", "deliver_due", "queue_runs", "retry_at", "send_run"]
