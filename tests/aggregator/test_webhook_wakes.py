"""Item changes wake webhook delivery only when a webhook can receive them, and a wake that only
asks for a job runs that job, not a whole tick (S6-01)."""

from __future__ import annotations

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
