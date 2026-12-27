"""Item changes wake webhook delivery only when a webhook can receive them, and a wake that only
asks for a job runs that job, not a whole tick (S6-01)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator.background_sync import BackgroundSync
from notesmcp.aggregator.scheduled_jobs import LAST_RUN_PREFIX
from notesmcp.aggregator.service import AggregatorService
from notesmcp.hooks.deliver_webhooks import JOB_NAME
from notesmcp.services import outbound_webhooks as webhooks
from tests.aggregator.test_outbound_webhooks import URL, _service


@pytest.fixture
async def svc() -> AsyncIterator[AggregatorService]:
    service = await _service()
    yield service
    await service.cache.close()


async def test_an_item_change_wakes_delivery_only_once_a_webhook_exists(
    svc: AggregatorService,
) -> None:
    ticker = BackgroundSync(service=svc)
    svc._background_sync = ticker
    # The first delivery run finds no webhook; from then on a write wakes nothing.
    await svc.run_due_jobs(svc.clock(), wanted=frozenset({JOB_NAME}))
    await svc.add_item(title="Buy milk")
    assert ticker._jobs_requested == set()
    await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    assert ticker._jobs_requested == {JOB_NAME}
    ticker._jobs_requested.clear()
    await svc.add_item(title="Pay rent")
    assert ticker._jobs_requested == {JOB_NAME}


async def test_a_wake_for_a_job_runs_only_that_job_until_a_full_tick_is_due(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticker = BackgroundSync(service=svc)
    await ticker._tick()  # the timed pass: every job checked, every due source
    reads: list[str] = []
    passes: list[object] = []
    real_get, real_due = svc.cache.get_app_setting, svc.due_sources

    async def counting_get(key: str) -> Any:
        if key.startswith(LAST_RUN_PREFIX):
            reads.append(key)
        return await real_get(key)

    def counting_due(now: Any) -> Any:
        passes.append(now)
        return real_due(now)

    monkeypatch.setattr(svc.cache, "get_app_setting", counting_get)
    monkeypatch.setattr(svc, "due_sources", counting_due)
    ticker.run_job_soon(JOB_NAME)
    await ticker._tick()
    assert (reads, passes) == ([], [])
    # A stream of wakes never starves the timed pass: once the interval has gone by, it runs.
    ticker._full_tick_at -= svc.settings.background_sync_interval_secs
    ticker.run_job_soon(JOB_NAME)
    await ticker._tick()
    assert len(passes) == 1 and len(reads) > 1


async def test_a_job_wake_does_not_push_back_the_next_full_pass() -> None:
    """After a job-only tick the loop waited a whole interval again, so the full pass came up
    to two intervals after the last one; it waits only for what is left (CodeRabbit on #241)."""
    import time

    service = await _service(background_sync_interval_secs=1)
    passes: list[float] = []
    real = service.due_sources

    def counting(now: Any) -> Any:
        passes.append(time.monotonic())
        return real(now)

    service.due_sources = counting  # type: ignore[method-assign]
    ticker = BackgroundSync(service=service)
    ticker.start()
    try:
        for _ in range(100):
            if passes:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.6)
        ticker.run_job_soon(JOB_NAME)  # a job-only tick, 0.6 s into the interval
        for _ in range(200):
            if len(passes) >= 2:
                break
            await asyncio.sleep(0.01)
        assert len(passes) >= 2
        assert passes[1] - passes[0] < 1.4
    finally:
        await ticker.stop()
        await service.cache.close()


async def test_a_process_without_the_background_work_waits_a_whole_interval() -> None:
    """A stdio session beside --web never runs a full pass, so its wait came out as zero and the
    loop spun on a whole core (code review of #241)."""
    service = await _service(background_sync_interval_secs=1)
    service.cache.claim_background_work = lambda: False  # type: ignore[method-assign]
    ticks = 0
    ticker = BackgroundSync(service=service)
    real = ticker._start_tick

    def counting() -> Any:
        nonlocal ticks
        ticks += 1
        return real()

    ticker._start_tick = counting  # type: ignore[method-assign]
    ticker.start()
    try:
        await asyncio.sleep(0.5)
        assert ticks == 1, f"{ticks} ticks in half an interval"
    finally:
        await ticker.stop()
        await service.cache.close()


async def test_a_change_made_while_its_delivery_is_finishing_is_delivered_right_after(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wake was kept for the next tick, up to a minute later: two quick record writes had the
    second one delivered long after the first."""
    ticker = BackgroundSync(service=svc)
    svc._background_sync = ticker
    await ticker._tick()
    finishing, release = asyncio.Event(), asyncio.Event()
    real = svc.cache.prune_webhook_attempts

    async def slow_prune(now: Any) -> None:
        finishing.set()
        await release.wait()
        await real(now)

    monkeypatch.setattr(svc.cache, "prune_webhook_attempts", slow_prune)
    ticker.run_job_soon(JOB_NAME)
    first = asyncio.create_task(ticker._tick())
    await finishing.wait()
    ticker.run_job_soon(JOB_NAME)
    await ticker._tick()  # the job is still running: its wake is kept, not asked for in a loop
    assert ticker._jobs_requested == set()
    release.set()
    await first
    assert ticker._jobs_requested == {JOB_NAME}


async def test_a_record_change_wakes_delivery_too(svc: AggregatorService) -> None:
    ticker = BackgroundSync(service=svc)
    svc._background_sync = ticker
    svc.announce_record_change("p1", "r1")
    assert ticker._jobs_requested == {JOB_NAME}
