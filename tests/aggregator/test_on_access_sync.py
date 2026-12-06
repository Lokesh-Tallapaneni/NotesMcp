"""Tests for AggregatorService.kick_stale_syncs() — on-access freshness trigger."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.service import AggregatorService
from notesmcp.aggregator.sync import ON_ACCESS_KICK_THROTTLE_SECS
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SourceStatus, SyncResult


class _FakeSource(BaseSource):
    def __init__(
        self,
        name: str,
        *,
        is_remote: bool = True,
        last_sync_at: datetime | None = None,
    ) -> None:
        self.name = name
        self.is_remote = is_remote
        self.identity = ""
        self.sync_calls = 0
        self._last_sync_at = last_sync_at

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        self.sync_calls += 1
        self._last_sync_at = datetime.now(UTC)
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=0,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": self.is_remote}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


def _stub(name: str) -> UnconfiguredSource:
    schema = CredentialSchema(source=name, title=name, fields=())
    return UnconfiguredSource(name=name, schema=schema)


async def _make_service(
    tmp_path,  # type: ignore[no-untyped-def]
    sources,  # type: ignore[no-untyped-def]
    settings_kwargs=None,  # type: ignore[no-untyped-def]
    clock=None,  # type: ignore[no-untyped-def]
):
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    settings = Settings(**(settings_kwargs or {}))
    kwargs = {
        "cache": cache,
        "sources": sources,
        "settings": settings,
        "credential_store": CredentialStore(cache=cache, master_key=None),
    }
    if clock is not None:
        kwargs["clock"] = clock
    return AggregatorService(**kwargs), cache  # type: ignore[arg-type]


async def _drain_tasks(svc: AggregatorService) -> None:
    if svc._sync._on_access_tasks:
        await asyncio.gather(*list(svc._sync._on_access_tasks), return_exceptions=True)


@pytest.mark.asyncio
async def test_kick_stale_syncs_skips_local(tmp_path) -> None:  # type: ignore[no-untyped-def]
    local = _FakeSource("local", is_remote=False)
    svc, cache = await _make_service(tmp_path, {"local": local}, {"local_stale_secs": 60})
    try:
        scheduled = await svc.kick_stale_syncs()
        await _drain_tasks(svc)
        assert scheduled == []
        assert local.sync_calls == 0
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_kick_stale_syncs_skips_unconfigured_sources(tmp_path) -> None:  # type: ignore[no-untyped-def]
    fresh = datetime.now(UTC) - timedelta(seconds=5)
    configured = _FakeSource("github", last_sync_at=fresh)
    sources = {
        "local": _FakeSource("local", is_remote=False),
        "github": configured,
        "notion": _stub("notion"),
        "azure": _stub("azure"),
        "todoist": _stub("todoist"),
        "linear": _stub("linear"),
        "jira": _stub("jira"),
        "slack": _stub("slack"),
    }
    svc, cache = await _make_service(
        tmp_path,
        sources,
        {"github_stale_secs": 600, "github_ratelimit_floor": 0},
    )
    try:
        scheduled = await svc.kick_stale_syncs()
        await _drain_tasks(svc)
        assert scheduled == []
        assert configured.sync_calls == 0
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_kick_stale_syncs_triggers_when_stale(tmp_path) -> None:  # type: ignore[no-untyped-def]
    stale = datetime.now(UTC) - timedelta(seconds=2000)
    src = _FakeSource("github", last_sync_at=stale)
    svc, cache = await _make_service(
        tmp_path,
        {"github": src},
        {"github_stale_secs": 600, "github_ratelimit_floor": 0},
    )
    try:
        scheduled = await svc.kick_stale_syncs()
        assert scheduled == ["github"]
        await _drain_tasks(svc)
        assert src.sync_calls == 1
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_kick_stale_syncs_throttle(tmp_path) -> None:  # type: ignore[no-untyped-def]
    base = datetime(2026, 1, 1, tzinfo=UTC)
    src = _FakeSource("github", last_sync_at=base - timedelta(seconds=2000))

    now = [base]

    def clock() -> datetime:
        return now[0]

    svc, cache = await _make_service(
        tmp_path,
        {"github": src},
        {"github_stale_secs": 600, "github_ratelimit_floor": 0},
        clock=clock,
    )
    try:
        first = await svc.kick_stale_syncs()
        assert first == ["github"]
        # Advance well within the throttle window.
        now[0] = now[0] + timedelta(seconds=ON_ACCESS_KICK_THROTTLE_SECS - 1)
        second = await svc.kick_stale_syncs()
        assert second == []
        await _drain_tasks(svc)
        # Only the first kick scheduled a sync.
        assert src.sync_calls == 1
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_kick_stale_syncs_returns_scheduled_names(tmp_path) -> None:  # type: ignore[no-untyped-def]
    stale = datetime.now(UTC) - timedelta(seconds=2000)
    fresh = datetime.now(UTC) - timedelta(seconds=5)
    a = _FakeSource("github", last_sync_at=stale)
    b = _FakeSource("notion", last_sync_at=fresh)
    c = _FakeSource("todoist", last_sync_at=stale)
    svc, cache = await _make_service(
        tmp_path,
        {"github": a, "notion": b, "todoist": c},
        {
            "github_stale_secs": 600,
            "notion_stale_secs": 600,
            "todoist_stale_secs": 600,
            "github_ratelimit_floor": 0,
            "notion_ratelimit_floor": 0,
            "todoist_ratelimit_floor": 0,
        },
    )
    try:
        scheduled = await svc.kick_stale_syncs()
        assert sorted(scheduled) == ["github", "todoist"]
        await _drain_tasks(svc)
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_kick_does_not_set_throttle_for_fresh_source(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Bug 5: a fresh source must not bump the throttle — subsequent kicks
    should still call sync_status to re-check, not silently short-circuit."""
    fresh = datetime.now(UTC) - timedelta(seconds=5)
    src = _FakeSource("github", last_sync_at=fresh)
    svc, cache = await _make_service(
        tmp_path,
        {"github": src},
        {"github_stale_secs": 600, "github_ratelimit_floor": 0},
    )
    status_calls = 0
    original = src.sync_status

    async def counting_status() -> SourceStatus:
        nonlocal status_calls
        status_calls += 1
        return await original()

    src.sync_status = counting_status  # type: ignore[method-assign]
    try:
        first = await svc.kick_stale_syncs()
        second = await svc.kick_stale_syncs()
        assert first == [] and second == []
        # Both calls should have probed sync_status — throttle did not advance
        # because nothing was actually scheduled.
        assert status_calls == 2
        assert src.sync_calls == 0
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_kick_stale_syncs_throttle_under_concurrency(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Two concurrent callers must not both pass the throttle and schedule.

    A `_kick_pending` sentinel is added before the sync_status() await so the
    second concurrent caller observes an in-flight kick and short-circuits
    without calling sync_status itself. The throttle timestamp only advances
    if a sync is actually scheduled (see Bug 5).
    """
    stale = datetime.now(UTC) - timedelta(seconds=2000)
    src = _FakeSource("github", last_sync_at=stale)
    status_calls = 0
    gate = asyncio.Event()
    original_sync_status = src.sync_status

    async def gated_sync_status() -> SourceStatus:
        nonlocal status_calls
        status_calls += 1
        # Block the first call long enough for the second kick to race in.
        await gate.wait()
        return await original_sync_status()

    src.sync_status = gated_sync_status  # type: ignore[method-assign]

    svc, cache = await _make_service(
        tmp_path,
        {"github": src},
        {"github_stale_secs": 600, "github_ratelimit_floor": 0},
    )
    try:
        first_task = asyncio.create_task(svc.kick_stale_syncs())
        # Yield so the first task enters sync_status and is parked on the gate.
        await asyncio.sleep(0)
        second_task = asyncio.create_task(svc.kick_stale_syncs())
        # Let the second task progress through its sync path.
        await asyncio.sleep(0)
        gate.set()
        first, second = await asyncio.gather(first_task, second_task)
        # Only the first caller paid for sync_status; the second short-circuited
        # on the throttle recorded before the first's await.
        assert status_calls == 1, status_calls
        await _drain_tasks(svc)
        scheduled_total = first + second
        assert scheduled_total == ["github"], scheduled_total
        assert src.sync_calls == 1, src.sync_calls
    finally:
        await cache.close()
