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
        # Whether this process held the database's background work on the last tick.
        self._owner: bool | None = None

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

    async def _run(self) -> None:
        interval = max(1, int(self._service.settings.background_sync_interval_secs))
        try:
            while not self._stopping.is_set():
                try:
                    with with_request_id(f"sync-{new_ulid()[-12:].lower()}"):
                        await self._tick()
                except Exception:
                    logger.exception("background_sync_tick_failed")
                if self._stopping.is_set():
                    break
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._woken.wait(), timeout=interval)
                self._woken.clear()
        except asyncio.CancelledError:
            raise

    async def _tick(self) -> None:
        now = self._service.clock()
        requested, self._requested = self._requested, set()
        jobs = frozenset(self._jobs_requested)
        self._jobs_requested.clear()
        if not self._runs_background_work():
            # Another process on this database syncs on a timer and runs the jobs; a sync asked
            # for here (a source connected in this session) still runs.
            await asyncio.gather(*(self._sync_one(name) for name in sorted(requested)))
            return
        names = set(self._service.due_sources(now)) | requested
        # Sources are independent, so their network syncs overlap, as sync_all does; due jobs run
        # beside them, and a failing job is logged without stopping a sync.
        await asyncio.gather(
            self._run_jobs(now, jobs),
            *(self._sync_one(name) for name in sorted(names)),
        )

    def _runs_background_work(self) -> bool:
        owner = self._service.cache.claim_background_work()
        if owner != self._owner:
            self._owner = owner
            logger.info("background_work_here" if owner else "background_work_in_another_process")
        return owner

    async def _run_jobs(self, now: datetime, wanted: frozenset[str]) -> None:
        try:
            await self._service.run_due_jobs(now, wanted=wanted)
        except Exception:
            logger.exception("scheduled_jobs_failed")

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
