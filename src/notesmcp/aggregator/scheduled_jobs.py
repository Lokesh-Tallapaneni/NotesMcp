"""Run the scheduled jobs that are due, from the background loop's tick."""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from notesmcp.hooks.contract import JobContext, JobSpec

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

# app_settings key holding a job's last run, so a restart does not rerun a job early.
LAST_RUN_PREFIX = "job_last_run:"


class ScheduledJobs:
    """Each job runs once ``every`` has passed since its last run, with its own timeout.

    A failing or slow job is logged by name and counted; it never stops the others or a sync.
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

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(spec.name for spec in self._specs)

    async def run_due(self, now: datetime, *, wanted: frozenset[str] = frozenset()) -> list[str]:
        """Run the jobs due at ``now`` and the ``wanted`` ones early; returns the names run."""
        ran: list[str] = []
        for spec in self._specs:
            key = LAST_RUN_PREFIX + spec.name
            last = await self._cache.get_app_setting(key)
            # A last run in the future means the clock went back: run rather than wait it out.
            early = spec.name in wanted
            if not early and last is not None and _not_due(datetime.fromisoformat(last), now, spec):
                continue
            try:
                await asyncio.wait_for(spec.run(self._context(spec, now)), spec.timeout_secs)
            except Exception:
                self.failures[spec.name] += 1
                logger.exception("scheduled_job_failed", extra={"job": spec.name})
            await self._cache.set_app_setting(key, now.isoformat())
            ran.append(spec.name)
        return ran


def _not_due(last: datetime, now: datetime, spec: JobSpec) -> bool:
    """Whether a job last run at ``last`` is not yet due at ``now``."""
    return last <= now and now - last < spec.every


__all__ = ["LAST_RUN_PREFIX", "ScheduledJobs"]
