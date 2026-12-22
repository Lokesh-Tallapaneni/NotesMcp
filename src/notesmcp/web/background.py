"""Background work a request starts: every fan-out shares one bounded, logged task set.

Sync-all, a source's sync and webhook-triggered syncs all run through ``spawn_background`` so
one process-wide semaphore bounds them.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable
from typing import Any, Final

from veloce import Veloce

from notesmcp.web import state as app_state

logger = logging.getLogger(__name__)

# Concurrency cap on background tasks fanned out by spawn_background (sync-all,
# webhook-triggered syncs, dashboard on-access kicks). A burst of provider
# webhooks would otherwise create one task per delivery with no ceiling —
# gate acquisition inside the wrapped coroutine keeps the fleet bounded
# without stalling the request that scheduled it.
BG_CONCURRENCY: Final[int] = 8


def _log_task_exception(t: asyncio.Task[Any]) -> None:
    # Surface failed background work — sync-all, webhook sync, dashboard
    # kick — that would otherwise disappear silently. Cancellation on
    # shutdown is not an error path.
    if t.cancelled():
        return
    exc = t.exception()
    if exc is not None:
        logger.error(
            "bg_task_failed",
            extra={"exc_class": type(exc).__name__, "task": t.get_name()},
            exc_info=exc,
        )


def spawn_background(app: Veloce, coro: Awaitable[Any]) -> asyncio.Task[Any]:
    """Run a coroutine in the background, gated by the app-wide background semaphore.

    Returns the task so a caller can wait on it briefly; callers that do not care may ignore it.

    The semaphore + task set live on ``app.state`` so multiple registered
    modules (webhooks, sources, dashboard) share one bounded fleet.
    """

    async def _gated() -> Any:
        async with app_state.bg_semaphore(app):
            return await coro

    task = asyncio.create_task(_gated())
    bg = app_state.bg_tasks(app)
    bg.add(task)
    task.add_done_callback(bg.discard)
    task.add_done_callback(_log_task_exception)
    return task


__all__ = ["BG_CONCURRENCY", "spawn_background"]
