"""Background sync ticker for AggregatorService.

Periodically inspects each configured remote source and, if its cached data
has aged past `<source>_stale_secs`, dispatches a sync via the existing
per-source lock path (`AggregatorService.sync_source`). Failures are logged
per-source and never abort the loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
from datetime import datetime
from typing import TYPE_CHECKING

from notesmcp.core.errors import RateLimitFloorReached
from notesmcp.core.ulid import new_ulid
from notesmcp.security.scope import with_request_id

if TYPE_CHECKING:
    from notesmcp.aggregator.service import AggregatorService

logger = logging.getLogger(__name__)


class BackgroundSync:
    """Owns the asyncio task that ticks AggregatorService syncs on a schedule."""

    def __init__(self, *, service: AggregatorService) -> None:
        self._service = service
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()
        self._woken = asyncio.Event()
        self._requested: set[str] = set()
        self._jobs_requested: set[str] = set()
        # When the last full pass (due syncs, every job checked) started, on the monotonic clock.
        self._full_tick_at = -math.inf
        # Whether this process held the database's background work on the last tick.
        self._owner: bool | None = None
        # Syncs and job runs started by ticks; the loop never waits for them, so one slow sync or
        # job delays nothing else, and a source still syncing is not started again.
        self._work: dict[str, asyncio.Task[None]] = {}
        self._job_runs: set[asyncio.Task[None]] = set()

    def start(self) -> None:
        if self._task is not None:
            return
        self._stopping.clear()
        self._task = asyncio.create_task(self._run(), name="aggregator-background-sync")

    def sync_soon(self, name: str) -> None:
        """Sync ``name`` on a tick that starts now, whether or not it is stale."""
        self._requested.add(name)
        self._woken.set()

    def run_job_soon(self, name: str) -> None:
        """Run the scheduled job ``name`` on a tick that starts now, whether or not it is due."""
        self._jobs_requested.add(name)
        self._woken.set()

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stopping.set()
        self._woken.set()
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None
        started = [*self._work.values(), *self._job_runs]
        for task in started:
            task.cancel()
        await asyncio.gather(*started, return_exceptions=True)

    async def _run(self) -> None:
        interval = max(1, int(self._service.settings.background_sync_interval_secs))
        try:
            while not self._stopping.is_set():
                started = time.monotonic()
                try:
                    with with_request_id(f"sync-{new_ulid()[-12:].lower()}"):
                        self._start_tick()
                except Exception:
                    logger.exception("background_sync_tick_failed")
                if self._stopping.is_set():
                    break
                # Wait only until the next full pass is due: a job-only tick in between does not
                # push it back by a whole interval. Without a full pass in the last interval (this
                # process does not run the background work, or the tick failed) a whole one.
                recent = self._full_tick_at > started - interval
                due_in = (self._full_tick_at if recent else started) + interval - time.monotonic()
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(max(0.0, due_in)):
                        await self._woken.wait()
                self._woken.clear()
        except asyncio.CancelledError:
            raise

    async def _tick(self) -> None:
        """Start one tick's work and wait for it (tests and one-off runs)."""
        await asyncio.gather(*self._start_tick())

    def _start_tick(self) -> list[asyncio.Task[None]]:
        """Start the syncs and jobs due now, each as its own task, and return them."""
        now = self._service.clock()
        requested, self._requested = self._requested, set()
        jobs = frozenset(self._jobs_requested)
        self._jobs_requested.clear()
        # A sync asked for while that source is still syncing runs on a later tick, after it.
        self._requested |= requested & self._work.keys()
        if not self._runs_background_work():
            # Another process on this database syncs on a timer and runs the jobs; a sync asked
            # for here (a source connected in this session) still runs.
            return [t for name in sorted(requested) if (t := self._start_sync(name))]
        interval = max(1, int(self._service.settings.background_sync_interval_secs))
        if jobs and not requested and time.monotonic() - self._full_tick_at < interval:
            # A wake that only asked for jobs (a write waking webhook delivery) runs those and
            # nothing else; the full pass still comes once the interval has gone by, however
            # many wakes arrive meanwhile.
            return [self._start_jobs(now, jobs, only_wanted=True)]
        self._full_tick_at = time.monotonic()
        names = set(self._service.due_sources(now)) | requested
        # Sources are independent, so their network syncs overlap, as sync_all does; due jobs run
        # beside them, and a failing job is logged without stopping a sync.
        job_run = self._start_jobs(now, jobs)
        return [job_run, *(t for name in sorted(names) if (t := self._start_sync(name)))]

    def _start_jobs(
        self, now: datetime, jobs: frozenset[str], *, only_wanted: bool = False
    ) -> asyncio.Task[None]:
        job_run = asyncio.create_task(
            self._run_jobs(now, jobs, only_wanted=only_wanted), name="scheduled-jobs"
        )
        self._job_runs.add(job_run)
        job_run.add_done_callback(self._job_runs.discard)
        return job_run

    def _start_sync(self, name: str) -> asyncio.Task[None] | None:
        """A task syncing ``name``; None while an earlier tick's sync of it still runs."""
        if name in self._work:
            return None
        task = asyncio.create_task(self._sync_one(name), name=f"background-sync-{name}")
        self._work[name] = task
        task.add_done_callback(lambda _t: self._work.pop(name, None))
        return task

    def _runs_background_work(self) -> bool:
        owner = self._service.cache.claim_background_work()
        if owner != self._owner:
            self._owner = owner
            logger.info("background_work_here" if owner else "background_work_in_another_process")
        return owner

    async def _run_jobs(
        self, now: datetime, wanted: frozenset[str], *, only_wanted: bool = False
    ) -> None:
        try:
            await self._service.run_due_jobs(now, wanted=wanted, only_wanted=only_wanted)
        except Exception:
            logger.exception("scheduled_jobs_failed")
            return
        # A change that came while its delivery was finishing is delivered now, not in a minute.
        for name in self._service.take_held_jobs():
            self.run_job_soon(name)

    async def _sync_one(self, name: str) -> None:
        try:
            await self._service.sync_source(name, join_running=True)
        except RateLimitFloorReached as e:
            logger.info(
                "background_sync_skipped_ratelimit",
                extra={
                    "source": name,
                    "remaining": e.remaining,
                    "floor": e.floor,
                },
            )
        except Exception:
            logger.warning(
                "background_sync_source_failed",
                extra={"source": name, "reason": "background_sync_failed"},
                exc_info=True,
            )


__all__ = ["BackgroundSync"]
