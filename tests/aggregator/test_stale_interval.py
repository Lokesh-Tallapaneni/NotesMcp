"""Every remote source resolves a positive staleness budget, so it syncs in the background."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.aggregator.background_sync import BackgroundSync
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.models import is_local
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SyncResult, SyncState
from notesmcp.registry import lookup
from notesmcp.sources._catalog import all_sources
from tests.databases import make_cache

_REMOTE = [e.name for e in all_sources() if not is_local(e.name)]


class _StaleSource(BaseSource):
    is_remote = True
    identity = ""

    def __init__(self, name: str) -> None:
        self.name = name
        self.sync_calls = 0

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        self.sync_calls += 1
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    def sync_state(self) -> SyncState:
        return SyncState(
            name=self.name,
            last_sync_at=datetime.now(UTC) - timedelta(days=1),
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


async def _service(tmp_path: Path, src: _StaleSource) -> tuple[AggregatorService, UnifiedCache]:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    svc = AggregatorService(
        cache=cache,
        sources={src.name: src},  # type: ignore[dict-item]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    return svc, cache


@pytest.mark.parametrize("name", _REMOTE)
async def test_every_registered_remote_source_has_a_positive_stale_interval(
    tmp_path: Path, name: str
) -> None:
    svc, cache = await _service(tmp_path, _StaleSource(name))
    try:
        assert svc.stale_secs_for(name) > 0
    finally:
        await cache.close()


@pytest.mark.parametrize("name", ["dropbox", "s3", "gdrive"])
async def test_blob_stores_use_the_blob_stale_setting(tmp_path: Path, name: str) -> None:
    svc, cache = await _service(tmp_path, _StaleSource(name))
    try:
        assert svc.stale_secs_for(name) == lookup.get(name).sync.stale_secs
    finally:
        await cache.close()


async def test_local_has_no_stale_interval(tmp_path: Path) -> None:
    svc, cache = await _service(tmp_path, _StaleSource("local"))
    try:
        assert svc.stale_secs_for("local") == 0
    finally:
        await cache.close()


async def test_a_stale_dropbox_is_kicked_on_access(tmp_path: Path) -> None:
    src = _StaleSource("dropbox")
    svc, cache = await _service(tmp_path, src)
    try:
        assert await svc.kick_stale_syncs() == ["dropbox"]
    finally:
        await cache.close()


async def test_a_stale_dropbox_syncs_in_the_background_tick(tmp_path: Path) -> None:
    src = _StaleSource("dropbox")
    svc, cache = await _service(tmp_path, src)
    try:
        await BackgroundSync(service=svc)._tick()
        assert src.sync_calls == 1
    finally:
        await cache.close()


async def test_due_sources_lists_a_remote_source_older_than_its_budget(tmp_path: Path) -> None:
    svc, cache = await _service(tmp_path, _StaleSource("github"))
    try:
        now = datetime.now(UTC)
        assert svc.due_sources(now) == ["github"]
        assert svc.due_sources(now - timedelta(days=2)) == []  # synced "after" that moment
    finally:
        await cache.close()
