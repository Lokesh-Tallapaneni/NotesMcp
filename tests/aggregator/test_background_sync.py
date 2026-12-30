from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SyncResult, SyncState
from tests.databases import make_cache


class _FakeSource(BaseSource):
    def __init__(
        self,
        name: str,
        *,
        is_remote: bool = True,
        last_sync_at: datetime | None = None,
        ratelimit_remaining: int | None = None,
        sync_raises: type[BaseException] | None = None,
    ) -> None:
        self.name = name
        self.is_remote = is_remote
        self.identity = ""
        self.sync_calls = 0
        self._last_sync_at = last_sync_at
        self._ratelimit_remaining = ratelimit_remaining
        self._sync_raises = sync_raises

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        self.sync_calls += 1
        if self._sync_raises is not None:
            raise self._sync_raises("boom")
        self._last_sync_at = datetime.now(UTC)
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    def sync_state(self) -> SyncState:
        return SyncState(
            name=self.name,
            last_sync_at=self._last_sync_at,
            ratelimit_remaining=self._ratelimit_remaining,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": self.is_remote}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


async def _make_service(tmp_path, sources, settings_kwargs=None):  # type: ignore[no-untyped-def]
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    settings = Settings(**(settings_kwargs or {}))
    return (
        AggregatorService(
            cache=cache,
            sources=sources,
            settings=settings,
            credential_store=CredentialStore(cache=cache, master_key=None),
        ),
        cache,
    )


@pytest.mark.asyncio
async def test_tick_syncs_stale_source(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from notesmcp.aggregator.background_sync import BackgroundSync

    stale = datetime.now(UTC) - timedelta(seconds=2000)
    src = _FakeSource("github", last_sync_at=stale)
    svc, cache = await _make_service(
        tmp_path,
        {"github": src},
        {"github_stale_secs": 600, "github_ratelimit_floor": 0},
    )
    try:
        bg = BackgroundSync(service=svc)
        await bg._tick()
        assert src.sync_calls == 1
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_tick_skips_fresh_source(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from notesmcp.aggregator.background_sync import BackgroundSync

    fresh = datetime.now(UTC) - timedelta(seconds=10)
    src = _FakeSource("github", last_sync_at=fresh)
    svc, cache = await _make_service(
        tmp_path,
        {"github": src},
        {"github_stale_secs": 600, "github_ratelimit_floor": 0},
    )
    try:
        bg = BackgroundSync(service=svc)
        await bg._tick()
        assert src.sync_calls == 0
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_tick_skips_local(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from notesmcp.aggregator.background_sync import BackgroundSync

    src = _FakeSource("local", is_remote=False)
    svc, cache = await _make_service(tmp_path, {"local": src}, {"local_stale_secs": 600})
    try:
        bg = BackgroundSync(service=svc)
        await bg._tick()
        assert src.sync_calls == 0
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_tick_skips_unconfigured(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from notesmcp.aggregator._stub import UnconfiguredSource
    from notesmcp.aggregator.background_sync import BackgroundSync
    from notesmcp.credentials.schema import CredentialSchema

    stub = UnconfiguredSource(
        name="github", schema=CredentialSchema(source="github", title="GitHub", fields=())
    )
    todoist = _FakeSource("todoist")
    svc, cache = await _make_service(tmp_path, {"github": stub, "todoist": todoist})
    try:
        bg = BackgroundSync(service=svc)
        await bg._tick()
        # The stub is passed over without failing the tick: the configured source still syncs.
        assert todoist.sync_calls == 1
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_tick_one_source_failure_does_not_stop_others(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from notesmcp.aggregator.background_sync import BackgroundSync

    old = datetime.now(UTC) - timedelta(seconds=2000)
    a = _FakeSource("github", last_sync_at=old, sync_raises=RuntimeError)
    b = _FakeSource("notion", last_sync_at=old)
    svc, cache = await _make_service(
        tmp_path,
        {"github": a, "notion": b},
        {
            "github_stale_secs": 60,
            "notion_stale_secs": 60,
            "github_ratelimit_floor": 0,
            "notion_ratelimit_floor": 0,
        },
    )
    try:
        bg = BackgroundSync(service=svc)
        await bg._tick()
        assert a.sync_calls == 1
        assert b.sync_calls == 1
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_tick_ratelimit_floor_skipped_at_info(tmp_path, caplog) -> None:  # type: ignore[no-untyped-def]
    import logging

    from notesmcp.aggregator.background_sync import BackgroundSync

    old = datetime.now(UTC) - timedelta(seconds=2000)
    src = _FakeSource("github", last_sync_at=old, ratelimit_remaining=10)
    svc, cache = await _make_service(
        tmp_path,
        {"github": src},
        {"github_stale_secs": 60, "github_ratelimit_floor": 50},
    )
    try:
        bg = BackgroundSync(service=svc)
        with caplog.at_level(logging.INFO, logger="notesmcp.aggregator.background_sync"):
            await bg._tick()
        assert src.sync_calls == 0
        skipped = [r for r in caplog.records if r.message == "background_sync_skipped_ratelimit"]
        assert len(skipped) == 1
        assert skipped[0].levelno == logging.INFO
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_start_stop_clean(tmp_path) -> None:  # type: ignore[no-untyped-def]
    src = _FakeSource("github", last_sync_at=datetime.now(UTC))
    svc, cache = await _make_service(
        tmp_path,
        {"github": src},
        {
            "github_stale_secs": 3600,
            "github_ratelimit_floor": 0,
            "background_sync_interval_secs": 60,
        },
    )

    def tickers() -> list[asyncio.Task[object]]:
        return [t for t in asyncio.all_tasks() if t.get_name() == "aggregator-background-sync"]

    try:
        svc.start_background_sync()
        svc.start_background_sync()  # idempotent: still one ticker
        await asyncio.sleep(0)
        (ticker,) = tickers()
        await svc.stop_background_sync()
        await svc.stop_background_sync()  # idempotent
        assert ticker.done() and tickers() == []
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_a_failing_archive_purge_does_not_stop_the_syncs(  # type: ignore[no-untyped-def]
    tmp_path, monkeypatch, caplog
) -> None:
    from notesmcp.aggregator import service as service_module
    from notesmcp.aggregator.background_sync import BackgroundSync

    async def broken_purge(service, *, now):  # type: ignore[no-untyped-def]
        raise PermissionError("attachment is locked")

    monkeypatch.setattr(service_module, "purge_expired", broken_purge)
    stale = datetime.now(UTC) - timedelta(seconds=2000)
    src = _FakeSource("github", last_sync_at=stale)
    svc, cache = await _make_service(
        tmp_path, {"github": src}, {"github_stale_secs": 600, "github_ratelimit_floor": 0}
    )
    try:
        await BackgroundSync(service=svc)._tick()
        assert src.sync_calls == 1
        assert "scheduled_job_failed" in caplog.text
    finally:
        await cache.close()


@pytest.mark.sqlite_only(reason="another process is stood in for by the SQLite claim file")
@pytest.mark.asyncio
async def test_a_process_without_the_background_work_runs_only_what_it_was_asked(  # type: ignore[no-untyped-def]
    tmp_path, monkeypatch
) -> None:
    from notesmcp.aggregator.background_sync import BackgroundSync
    from notesmcp.storage.file_lock import FileLock
    from notesmcp.storage.sqlite.driver import BACKGROUND_LOCK_SUFFIX

    stale = datetime.now(UTC) - timedelta(seconds=2000)
    due = _FakeSource("github", last_sync_at=stale)
    asked = _FakeSource("todoist", last_sync_at=datetime.now(UTC))
    svc, cache = await _make_service(
        tmp_path,
        {"github": due, "todoist": asked},
        {"github_stale_secs": 600, "github_ratelimit_floor": 0, "todoist_ratelimit_floor": 0},
    )
    jobs_run: list[object] = []

    async def run_due_jobs(now, *, wanted, only_wanted=False):  # type: ignore[no-untyped-def]
        jobs_run.append(now)
        return []

    monkeypatch.setattr(svc, "run_due_jobs", run_due_jobs)
    elsewhere = FileLock.acquire(Path(f"{tmp_path / 'u.db'}{BACKGROUND_LOCK_SUFFIX}"))
    assert elsewhere is not None
    try:
        bg = BackgroundSync(service=svc)
        bg.sync_soon("todoist")
        await bg._tick()
        assert (due.sync_calls, asked.sync_calls, jobs_run) == (0, 1, [])
        elsewhere.release()  # the other process ended: this one takes over on its next tick
        await bg._tick()
        assert due.sync_calls == 1 and len(jobs_run) == 1
    finally:
        elsewhere.release()
        await cache.close()


@pytest.mark.asyncio
async def test_a_slow_sync_holds_up_neither_another_source_nor_the_next_tick(  # type: ignore[no-untyped-def]
    tmp_path,
) -> None:
    import asyncio

    from notesmcp.aggregator.background_sync import BackgroundSync

    release = asyncio.Event()

    class _Slow(_FakeSource):
        async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
            self.sync_calls += 1
            await release.wait()
            return await super().sync(since=since, identity=identity)

    class _StaysStale(_FakeSource):
        async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
            self.sync_calls += 1
            return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    stale = datetime.now(UTC) - timedelta(seconds=2000)
    slow, quick = _Slow("github", last_sync_at=stale), _StaysStale("todoist", last_sync_at=stale)
    svc, cache = await _make_service(
        tmp_path,
        {"github": slow, "todoist": quick},
        {
            "github_stale_secs": 600,
            "todoist_stale_secs": 600,
            "github_ratelimit_floor": 0,
            "todoist_ratelimit_floor": 0,
            "background_sync_interval_secs": 1,
        },
    )
    bg = BackgroundSync(service=svc)
    try:
        bg.start()
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(20):
                while quick.sync_calls < 2:
                    await asyncio.sleep(0.01)
        # The loop went on ticking while github's first sync still ran, and never started another.
        assert quick.sync_calls >= 2 and slow.sync_calls == 1
    finally:
        release.set()
        await bg.stop()
        await cache.close()
