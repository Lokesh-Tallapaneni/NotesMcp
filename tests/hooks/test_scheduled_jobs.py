"""Scheduled jobs: found in hooks/, run from the background tick once their interval has passed."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.aggregator.scheduled_jobs import LAST_RUN_PREFIX, ScheduledJobs
from notesmcp.cache.unified import UnifiedCache
from notesmcp.hooks.contract import JobContext, JobSpec, Maintenance, every
from notesmcp.hooks.discovery import discover_jobs
from tests.databases import make_cache

NOW = datetime(2026, 6, 1, 12, tzinfo=UTC)


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(tmp_path / "j.db")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _nothing(at: datetime) -> int:
    return 0


async def _none(at: datetime) -> None:
    return None


async def _none_now() -> None:
    return None


def _context(spec: JobSpec, now: datetime) -> JobContext:
    return JobContext(
        name=spec.name,
        logger=logging.LoggerAdapter(logging.getLogger("t"), {"job": spec.name}),
        now=now,
        maintenance=Maintenance(
            purge_archived=_nothing,
            prune_change_log=_none,
            purge_idempotency_keys=_nothing,
            prune_record_failures=_none,
            prune_webhook_attempts=_none,
            prune_automation_runs=_none,
            prune_agent_runs=_none,
            prune_agent_messages=_nothing,
            purge_oauth=_nothing,
            refresh_planner_stats=_none_now,
        ),
        deliver_webhooks=_nothing,
        deliver_automations=_nothing,
        check_updates=_none,
    )


def _counting(name: str, runs: list[str], *, fail: bool = False) -> JobSpec:
    @every(name=name, hours=1)
    async def job(ctx: JobContext) -> None:
        runs.append(ctx.name)
        if fail:
            raise RuntimeError("boom")

    return job


def test_the_built_in_maintenance_jobs_are_found() -> None:
    jobs = {spec.name: spec for spec in discover_jobs()}
    assert set(jobs) >= {
        "purge_archived",
        "prune_change_log",
        "purge_idempotency_keys",
        "prune_record_failures",
        "deliver_webhooks",
        "prune_agent_messages",
        "purge_oauth",
        "refresh_planner_stats",
    }
    assert all(spec.default_enabled for spec in jobs.values())


def test_a_job_needs_a_positive_interval() -> None:
    with pytest.raises(ValueError, match="positive interval"):
        every(name="never")


async def test_a_job_runs_once_per_interval_and_its_last_run_survives_a_restart(
    cache: UnifiedCache,
) -> None:
    runs: list[str] = []
    specs = (_counting("tidy", runs),)
    assert await ScheduledJobs(specs, cache=cache, context=_context).run_due(NOW) == ["tidy"]
    assert (
        await ScheduledJobs(specs, cache=cache, context=_context).run_due(
            NOW + timedelta(minutes=59)
        )
        == []
    )
    assert await ScheduledJobs(specs, cache=cache, context=_context).run_due(
        NOW + timedelta(hours=1)
    ) == ["tidy"]
    assert runs == ["tidy", "tidy"]
    assert (
        await cache.get_app_setting(LAST_RUN_PREFIX + "tidy")
        == (NOW + timedelta(hours=1)).isoformat()
    )


async def test_a_clock_that_went_back_runs_the_job_rather_than_waiting(
    cache: UnifiedCache,
) -> None:
    runs: list[str] = []
    jobs = ScheduledJobs((_counting("tidy", runs),), cache=cache, context=_context)
    await jobs.run_due(NOW)
    assert await jobs.run_due(NOW - timedelta(days=1)) == ["tidy"]


async def test_a_failing_job_is_counted_and_the_next_one_still_runs(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture
) -> None:
    runs: list[str] = []
    jobs = ScheduledJobs(
        (_counting("a_breaks", runs, fail=True), _counting("b_works", runs)),
        cache=cache,
        context=_context,
    )
    assert await jobs.run_due(NOW) == ["a_breaks", "b_works"]
    assert runs == ["a_breaks", "b_works"] and jobs.failures == {"a_breaks": 1}
    assert "scheduled_job_failed" in caplog.text
    # A failed run still counts as a run, so a broken job is not retried every tick.
    assert await jobs.run_due(NOW + timedelta(minutes=1)) == []


async def test_record_failures_are_pruned_by_age_and_cap_in_every_project(
    cache: UnifiedCache,
) -> None:
    conn = cache._require_conn()
    rows = [
        ("p1", "old", (NOW - timedelta(days=40)).isoformat()),
        *[("p1", f"n{i}", (NOW - timedelta(minutes=i)).isoformat()) for i in range(4)],
        ("p2", "keep", (NOW - timedelta(days=1)).isoformat()),
    ]
    await conn.executemany(
        "INSERT INTO record_failures (id, project_id, type_name, signature, author, actor_kind, "
        "errors_json, payload_json, first_at, last_at) VALUES (?, ?, 't', ?, 'a', 'agent', '[]', "
        "'{}', ?, ?)",
        [(f"{p}-{sig}", p, sig, at, at) for p, sig, at in rows],
    )
    older = (NOW - timedelta(days=30)).isoformat()
    await cache.records.prune_record_failures(older_than=older, keep=3)
    async with conn.execute("SELECT project_id, signature FROM record_failures") as cur:
        left = {(str(r[0]), str(r[1])) async for r in cur}
    assert left == {("p1", "n0"), ("p1", "n1"), ("p1", "n2"), ("p2", "keep")}


async def test_a_slow_job_holds_up_neither_the_others_nor_the_next_tick(
    cache: UnifiedCache,
) -> None:
    import asyncio

    release = asyncio.Event()
    started: list[str] = []
    runs: list[str] = []

    @every(name="a_download", minutes=1)
    async def slow(ctx: JobContext) -> None:
        started.append(ctx.name)
        await release.wait()

    jobs = ScheduledJobs((slow, _counting("b_deliver", runs)), cache=cache, context=_context)
    first = asyncio.create_task(jobs.run_due(NOW))
    for _ in range(200):
        if runs:
            break
        await asyncio.sleep(0.01)
    assert runs == ["b_deliver"]
    # A later tick runs what is due again and leaves the job still running alone.
    assert await jobs.run_due(NOW + timedelta(hours=2)) == ["b_deliver"]
    assert started == ["a_download"]
    release.set()
    assert await first == ["a_download", "b_deliver"]


async def test_a_cancelled_run_waits_until_every_job_has_ended(cache: UnifiedCache) -> None:
    """At shutdown the run ended with its first job; the others were still inside a statement when
    the database closed, and on Postgres every later one was then refused."""
    started: list[str] = []
    ended: list[str] = []

    def job(name: str, cleanup_secs: float) -> JobSpec:
        async def run(ctx: JobContext) -> None:
            started.append(name)
            try:
                await asyncio.sleep(60)
            finally:
                await asyncio.sleep(cleanup_secs)
                ended.append(name)

        return JobSpec(name=name, every=timedelta(minutes=1), run=run)

    jobs = ScheduledJobs(
        (job("a_quick", 0), job("b_slow_to_end", 0.2)), cache=cache, context=_context
    )
    running = asyncio.create_task(jobs.run_due(NOW))
    while len(started) < 2:
        await asyncio.sleep(0.01)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert ended == ["a_quick", "b_slow_to_end"]


async def test_two_ticks_at_once_run_a_due_job_once(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tick that is still reading last-run times must not let another pick the same job: it
    ran twice and sent its webhooks twice (S6-02)."""
    runs: list[str] = []

    async def deliver(ctx: JobContext) -> None:
        runs.append(ctx.name)
        await asyncio.sleep(0.05)

    jobs = ScheduledJobs(
        (JobSpec(name="deliver", every=timedelta(minutes=1), run=deliver),),
        cache=cache,
        context=_context,
    )
    read = cache.get_app_setting
    both_reading = asyncio.Barrier(2)

    async def slow_read(key: str) -> str | None:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(0.5):
                await both_reading.wait()  # both ticks are past their "already running?" check
        return await read(key)

    monkeypatch.setattr(cache, "get_app_setting", slow_read)
    await asyncio.gather(jobs.run_due(NOW), jobs.run_due(NOW))
    assert runs == ["deliver"]


async def test_a_failed_selection_leaves_no_job_marked_running(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first job is chosen, the second's lookup fails: neither may stay claimed, or every
    later tick would skip it until a restart."""
    runs: list[str] = []

    async def record(ctx: JobContext) -> None:
        runs.append(ctx.name)

    jobs = ScheduledJobs(
        tuple(
            JobSpec(name=name, every=timedelta(minutes=1), run=record)
            for name in ("first", "second")
        ),
        cache=cache,
        context=_context,
    )
    read = cache.get_app_setting

    async def second_fails(key: str) -> str | None:
        if key.endswith("second"):
            raise RuntimeError("database busy")
        return await read(key)

    with monkeypatch.context() as patch:
        patch.setattr(cache, "get_app_setting", second_fails)
        with pytest.raises(RuntimeError):
            await jobs.run_due(NOW)
    assert sorted(await jobs.run_due(NOW)) == ["first", "second"]
    assert sorted(runs) == ["first", "second"]


async def test_an_early_run_asked_while_another_tick_holds_the_job_is_kept(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A change asks for webhooks now while a tick that finds them not yet due holds the job:
    the next tick still runs them early instead of waiting for the schedule."""
    runs: list[str] = []

    async def deliver(ctx: JobContext) -> None:
        runs.append(ctx.name)

    jobs = ScheduledJobs(
        (JobSpec(name="deliver", every=timedelta(minutes=1), run=deliver),),
        cache=cache,
        context=_context,
    )
    await cache.set_app_setting(LAST_RUN_PREFIX + "deliver", NOW.isoformat())  # not due
    read = cache.get_app_setting
    holding, release = asyncio.Event(), asyncio.Event()

    async def slow_read(key: str) -> str | None:
        holding.set()
        await release.wait()
        return await read(key)

    monkeypatch.setattr(cache, "get_app_setting", slow_read)
    first = asyncio.create_task(jobs.run_due(NOW))
    await holding.wait()
    assert await jobs.run_due(NOW, wanted=frozenset({"deliver"})) == []  # held by the first
    release.set()
    assert await first == []  # the first tick found it not due
    assert await jobs.run_due(NOW) == ["deliver"] and runs == ["deliver"]
