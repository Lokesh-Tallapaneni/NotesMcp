"""track_sync decides once, for every source, when a run counts as a sync (``synced_at``)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from notesmcp.core.errors import AdapterError
from notesmcp.providers.sync import track_sync

_LOG = logging.getLogger(__name__)
_T = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


async def test_a_run_that_reached_the_end_is_synced_at_the_clock() -> None:
    async with track_sync("x", _LOG, clock=lambda: _T) as state:
        state.upserted = 3
    assert state.result.outcome == "ok" and state.synced_at == _T


async def test_a_run_cut_by_its_budget_is_not_synced_so_the_next_tick_carries_on() -> None:
    async with track_sync("x", _LOG, clock=lambda: _T) as state:
        state.partial = True
    assert state.result.outcome == "partial" and state.synced_at is None


async def test_a_run_that_skipped_unreadable_parts_is_synced_and_partial() -> None:
    async with track_sync("x", _LOG, clock=lambda: _T) as state:
        state.skipped = True
    assert state.result.outcome == "partial" and state.synced_at == _T


async def test_a_failed_run_is_not_synced() -> None:
    async with track_sync("x", _LOG, clock=lambda: _T) as state:
        raise AdapterError(backend="x", message="down")
    assert state.result.outcome == "failed" and state.synced_at is None
