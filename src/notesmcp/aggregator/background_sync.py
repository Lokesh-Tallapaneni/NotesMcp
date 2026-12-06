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
from typing import TYPE_CHECKING

from notesmcp.aggregator.archive_purge import purge_expired
from notesmcp.core.errors import RateLimitFloorReached
from notesmcp.core.models import is_local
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

    def start(self) -> None:
        if self._task is not None:
            return
        self._stopping.clear()
        self._task = asyncio.create_task(self._run(), name="aggregator-background-sync")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stopping.set()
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
                try:
                    await asyncio.wait_for(self._stopping.wait(), timeout=interval)
                except TimeoutError:
                    continue
                else:
                    return
        except asyncio.CancelledError:
            raise

    async def _tick(self) -> None:
        now = self._service.clock()
        # Maintenance must not block syncs: a failed purge is logged and the sources still run.
        try:
            await purge_expired(self._service, now=now)
        except Exception:
            logger.exception("archive_purge_failed")
        due: list[str] = []
        for name, source in list(self._service.sources.items()):
            if is_local(name):
                continue
            if not self._service.is_configured(name):
                continue
            if self._service.stale_secs_for(name) <= 0:
                continue
            try:
                status = await source.sync_status()
            except Exception:
                logger.warning(
                    "background_sync_status_failed",
                    extra={"source": name, "reason": "sync_status_failed"},
                )
                continue
            if not self._service.is_stale_at(name, status, now=now):
                continue
            due.append(name)
        # Sources are independent, so their network syncs overlap, as sync_all does.
        await asyncio.gather(*(self._sync_one(name) for name in due))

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
