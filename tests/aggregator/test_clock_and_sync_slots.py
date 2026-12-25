"""Syncs share a cap on how many write at once, and the aggregator reads time from its clock."""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from notesmcp.aggregator.events import EventBus
from notesmcp.aggregator.hook_runner import HookRunner
from notesmcp.aggregator.locks import LockRegistry
from notesmcp.aggregator.people import PeopleCollaborator
from notesmcp.aggregator.service import AggregatorService
from notesmcp.aggregator.sync import MAX_PARALLEL_SYNCS, SyncCollaborator
from notesmcp.config import Settings
from notesmcp.core.fence import Fence
from notesmcp.credentials.store import CredentialStore
from notesmcp.hooks.contract import HookContext, HookSpec
from notesmcp.providers.contract import SyncResult, SyncState
from notesmcp.services.agent_context import agent_context
from tests.aggregator.test_agent_context import _NoopSource
from tests.aggregator.test_sync_rate_limit_floor import _Cache, _Settings
from tests.aggregators import agg_for
from tests.databases import make_cache

_T = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)


class _Counting(_NoopSource):
    """Holds its sync open until released and records how many ran at once."""

    active = 0
    peak = 0

    async def sync(self, *, since: Any, identity: Any) -> SyncResult:
        type(self).active += 1
        type(self).peak = max(type(self).peak, type(self).active)
        try:
            await self.gate.wait()
        finally:
            type(self).active -= 1
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")


async def test_no_more_than_the_cap_of_syncs_run_at_once() -> None:
    sources = {f"s{n}": _Counting(f"s{n}") for n in range(MAX_PARALLEL_SYNCS + 2)}
    for source in sources.values():
        source.gate.clear()

    collab = SyncCollaborator(
        cache=_Cache(),  # type: ignore[arg-type]
        sources=sources,  # type: ignore[arg-type]
        settings=_Settings(),  # type: ignore[arg-type]
        credential_store=None,  # type: ignore[arg-type]
        clock=lambda: _T,
        locks=LockRegistry(),
        events=EventBus(),
        hooks=HookRunner((), context=_no_hook_context, coalesce=nullcontext),
        people=PeopleCollaborator(cache=None, sources={}),  # type: ignore[arg-type]
    )
    running = asyncio.gather(*(collab.sync_source(name) for name in sources))
    for _ in range(20):
        await asyncio.sleep(0)
    assert _Counting.active == MAX_PARALLEL_SYNCS
    for source in sources.values():
        source.gate.set()
    results = await asyncio.wait_for(running, 5)
    assert all(r.outcome == "ok" for r in results)
    assert _Counting.peak == MAX_PARALLEL_SYNCS


class _SyncedAMinuteAgo(_NoopSource):
    def sync_state(self) -> SyncState:
        status = super().sync_state()
        return replace(status, last_sync_at=_T - timedelta(seconds=90))


async def test_ages_and_the_agent_context_time_come_from_the_clock(tmp_path: Any) -> None:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        svc = AggregatorService(
            cache=cache,
            sources={"local": _SyncedAMinuteAgo("local", is_remote=False)},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
            clock=lambda: _T,
        )
        assert svc.clock() == _T
        assert [c.last_sync_age_secs for c in await svc.list_sources()] == [90]
        assert (await agent_context(svc)).generated_at == _T.isoformat()
    finally:
        await cache.close()


def _no_hook_context(spec: HookSpec) -> HookContext:
    raise AssertionError(f"no hook should run here: {spec.name}")


async def test_agent_rows_are_stamped_from_the_aggregators_clock(tmp_path: Any) -> None:
    from notesmcp.services import agent_chats

    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        AggregatorService(
            cache=cache,
            sources={},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
            clock=lambda: _T,
        )
        chat = await cache.agents.ensure_direct_chat("plan", now="2026-01-01T00:00:00+00:00")
        await agent_chats.change_chat(agg_for(cache), chat.id, archived=True)
        archived = await cache.agents.get_chat(chat.id)
        assert archived is not None and archived.archived_at == _T.isoformat()
        # A fenced copy shares the store, so its writes keep the same clock.
        fence = Fence(roots=(), read=frozenset(), write=frozenset())
        assert cache.get_fenced_copy(fence).agents.clock() == _T
    finally:
        await cache.close()
