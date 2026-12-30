"""Run the scheduled jobs that are due, from the background loop's tick."""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from notesmcp.core.waiting import gather_to_end
from notesmcp.hooks.contract import JobContext, JobSpec

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

# app_settings key holding a job's last run, so a restart does not rerun a job early.
LAST_RUN_PREFIX = "job_last_run:"


class ScheduledJobs:
    """Each job runs once ``every`` has passed since its last run, with its own timeout.

    Due jobs run side by side, so a slow one (an update download) never holds up the others; a
    job still running from an earlier tick is not started again. A failing or slow job is logged
    by name and counted; it never stops the others or a sync.
    """

    def __init__(
        self,
        specs: tuple[JobSpec, ...],
        *,
        cache: UnifiedCache,
        context: Callable[[JobSpec, datetime], JobContext],
    ) -> None:
        self._specs = specs
        self._cache = cache
        self._context = context
        self.failures: Counter[str] = Counter()
        self._running: set[str] = set()
        # Early runs asked for while another tick held the job: honoured once it ends (take_held).
        self._wanted_later: set[str] = set()

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(spec.name for spec in self._specs)

    async def run_due(
        self, now: datetime, *, wanted: frozenset[str] = frozenset(), only_wanted: bool = False
    ) -> list[str]:
        """Run the jobs due at ``now`` and the ``wanted`` ones early; returns the names run.
        ``only_wanted``: run just the wanted ones, reading no other job's last run."""
        wanted = wanted | self._wanted_later
        self._wanted_later.clear()
        # Claimed before the first await: a tick running meanwhile skips these instead of picking
        # the same job and running it (and sending its webhooks) a second time.
        candidates = [
            spec
            for spec in self._specs
            if spec.name not in self._running and (spec.name in wanted or not only_wanted)
        ]
        # An early run asked for a job another tick holds is kept, not dropped with this tick.
        self._wanted_later.update(wanted - {spec.name for spec in candidates})
        self._running.update(spec.name for spec in candidates)
        due: list[JobSpec] = []
        try:
            for spec in candidates:
                if spec.name in wanted:  # asked for early: due whenever it last ran
                    due.append(spec)
                    continue
                last = await self._cache.get_app_setting(LAST_RUN_PREFIX + spec.name)
                # A last run in the future means the clock went back: run rather than wait it out.
                if last is None or not _not_due(datetime.fromisoformat(last), now, spec):
                    due.append(spec)
        except BaseException:
            # Nothing reached a worker: every claim is freed, the early runs kept for later.
            self._running.difference_update(spec.name for spec in candidates)
            self._wanted_later.update(wanted & {spec.name for spec in candidates})
            raise
        self._running.difference_update(spec.name for spec in candidates if spec not in due)
        await gather_to_end(self._run_one(spec, now) for spec in due)
        return [spec.name for spec in due]

    def take_held(self) -> frozenset[str]:
        """The jobs asked for early while they ran and now free to run again, handed over once."""
        held = frozenset(self._wanted_later & set(self.names) - self._running)
        self._wanted_later -= held
        return held

    async def _run_one(self, spec: JobSpec, now: datetime) -> None:
        try:
            async with asyncio.timeout(spec.timeout_secs):
                await spec.run(self._context(spec, now))
        except Exception:
            self.failures[spec.name] += 1
            logger.exception("scheduled_job_failed", extra={"job": spec.name})
        finally:
            self._running.discard(spec.name)
        # A failed run still counts, so a broken job is not retried on every tick.
        await self._cache.set_app_setting(LAST_RUN_PREFIX + spec.name, now.isoformat())


def _not_due(last: datetime, now: datetime, spec: JobSpec) -> bool:
    """Whether a job last run at ``last`` is not yet due at ``now``."""
    return last <= now and now - last < spec.every


__all__ = ["LAST_RUN_PREFIX", "ScheduledJobs"]
