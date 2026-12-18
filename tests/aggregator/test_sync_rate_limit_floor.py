"""A sync stops before it spends a provider's last requests (rate-limit floor)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from notesmcp.aggregator.hook_runner import HookRunner
from notesmcp.aggregator.people import PeopleCollaborator
from notesmcp.aggregator.sync import SyncCollaborator
from notesmcp.core.errors import RateLimitFloorReached
from notesmcp.core.sync_changes import SyncChanges
from notesmcp.hooks.contract import HookContext, HookSpec
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import SyncResult, SyncState


class _Source(BaseSource):
    is_remote = True
    name = "github"
    identity = ""

    def __init__(self, remaining: int | None, resets_at: datetime | None = None) -> None:
        self._remaining = remaining
        self._resets_at = resets_at
        self.synced = 0

    def sync_state(self) -> SyncState:
        return SyncState(
            name="github",
            last_sync_at=None,
            ratelimit_remaining=self._remaining,
            ratelimit_resets_at=self._resets_at,
            last_error=None,
            next_retry_after=None,
        )

    async def sync(self, *, since: Any, identity: Any) -> SyncResult:
        self.synced += 1
        return SyncResult(
            items_upserted=1, items_deleted=0, duration_ms=1, outcome="ok", error=None
        )


class _Cache:
    def get_source_store(self, _name: str) -> Any:
        return SimpleNamespace(
            take_changes=SyncChanges, begin_run=lambda: None, end_run=lambda: None
        )

    async def find_item_rows(self, **_kwargs: Any) -> list[dict[str, Any]]:
        return []

    async def set_source_sync_state(self, _name: str, **_state: Any) -> None:
        return None

    async def remove_orphan_placeholders(self, *, source: str) -> list[str]:
        return []


class _Settings:
    github_ratelimit_floor = 100

    def ratelimit_floor(self, source: str) -> int:
        return int(getattr(self, f"{source}_ratelimit_floor", 0))


_NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _collab(source: _Source, now: datetime | None = None) -> SyncCollaborator:
    from notesmcp.aggregator.events import EventBus
    from notesmcp.aggregator.locks import LockRegistry

    return SyncCollaborator(
        cache=_Cache(),  # type: ignore[arg-type]
        sources={"github": source},  # type: ignore[dict-item]
        settings=_Settings(),  # type: ignore[arg-type]
        credential_store=None,  # type: ignore[arg-type]
        clock=lambda: now or datetime.now(UTC),
        locks=LockRegistry(),
        events=EventBus(),
        hooks=HookRunner((), context=_no_hook_context, coalesce=nullcontext),
        people=PeopleCollaborator(cache=None, sources={}),  # type: ignore[arg-type]
    )


async def test_a_source_below_its_floor_is_not_synced() -> None:
    source = _Source(remaining=10)
    with pytest.raises(RateLimitFloorReached) as refused:
        await _collab(source).sync_source("github")
    assert (refused.value.remaining, refused.value.floor) == (10, 100)
    assert source.synced == 0


async def test_sync_all_reports_a_skipped_source_instead_of_raising() -> None:
    source = _Source(remaining=10)
    results = await _collab(source).sync_all()
    assert results["github"].outcome == "skipped_ratelimit"
    assert source.synced == 0


async def test_a_source_above_its_floor_is_synced() -> None:
    source = _Source(remaining=500)
    result = await _collab(source).sync_source("github")
    assert result.outcome == "ok" and source.synced == 1


async def test_an_unknown_remaining_count_does_not_block_the_sync() -> None:
    source = _Source(remaining=None)
    assert (await _collab(source).sync_source("github")).outcome == "ok"


async def test_a_source_below_its_floor_is_refused_until_the_reset_time() -> None:
    source = _Source(remaining=10, resets_at=_NOW + timedelta(minutes=5))
    with pytest.raises(RateLimitFloorReached):
        await _collab(source, now=_NOW + timedelta(minutes=4)).sync_source("github")
    assert source.synced == 0


async def test_a_source_below_its_floor_syncs_again_after_the_reset_time() -> None:
    source = _Source(remaining=10, resets_at=_NOW + timedelta(minutes=5))
    result = await _collab(source, now=_NOW + timedelta(minutes=5)).sync_source("github")
    assert result.outcome == "ok" and source.synced == 1


def _no_hook_context(spec: HookSpec) -> HookContext:
    raise AssertionError(f"no hook should run here: {spec.name}")
