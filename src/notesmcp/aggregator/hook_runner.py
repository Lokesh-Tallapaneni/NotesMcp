"""Run the hooks an event matches, in the background: a hook never fails or delays its cause."""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager

from notesmcp.hooks.contract import HookContext, HookEvent, HookSpec

logger = logging.getLogger(__name__)


class HookRunner:
    """The hooks that are switched on, and the background runs of the ones an event matches."""

    def __init__(
        self,
        specs: Sequence[HookSpec],
        *,
        context: Callable[[HookSpec], HookContext],
        coalesce: Callable[[], AbstractContextManager[None]],
    ) -> None:
        self._specs = tuple(specs)
        self._context = context
        self._coalesce = coalesce
        self._tasks: set[asyncio.Task[None]] = set()
        self.failures: Counter[str] = Counter()

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(spec.name for spec in self._specs)

    def _chosen(self, event: HookEvent) -> list[HookSpec]:
        return [spec for spec in self._specs if spec.matches(event) and self._wanted(spec, event)]

    def dispatch(self, event: HookEvent) -> None:
        """Start the matching hooks in the background, in ``order``; returns at once."""
        chosen = self._chosen(event)
        if not chosen:
            return
        task = asyncio.get_running_loop().create_task(self._run(chosen, event))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _wanted(self, spec: HookSpec, event: HookEvent) -> bool:
        try:
            return spec.when(event)
        except Exception:
            logger.exception("hook_when_failed", extra={"hook": spec.name})
            self.failures[spec.name] += 1
            return False

    async def run_inline(self, event: HookEvent) -> None:
        """Run the matching hooks now and wait for them; a failure is logged, never raised."""
        for spec in self._chosen(event):
            await self._run_one(spec, event)

    async def _run(self, chosen: list[HookSpec], event: HookEvent) -> None:
        # The live updates the hooks cause reach open pages as one event.
        with self._coalesce():
            for spec in chosen:
                await self._run_one(spec, event)

    async def _run_one(self, spec: HookSpec, event: HookEvent) -> None:
        try:
            async with asyncio.timeout(spec.timeout_secs):
                await spec.run(event, self._context(spec))
        except Exception:
            # TimeoutError included: one slow or broken hook never stops the next.
            logger.exception(
                "hook_failed",
                extra={"hook": spec.name, "event": event.name, "source": event.source},
            )
            self.failures[spec.name] += 1

    async def drain(self) -> None:
        """Wait for the hook runs started so far."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def aclose(self) -> None:
        """Cancel the hook runs still going."""
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)


__all__ = ["HookRunner"]
