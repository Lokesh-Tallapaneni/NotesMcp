"""A source's last sync time and last error survive a restart."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest_asyncio

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from tests.aggregator.test_unexpected_sync_error import _Source

ServiceFor = Callable[[_Source], AggregatorService]


@pytest_asyncio.fixture
async def service_for(tmp_path: Path) -> AsyncIterator[ServiceFor]:
    """Build services over one database, as a process and its restart would."""
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()

    def build(source: _Source) -> AggregatorService:
        return AggregatorService(
            cache=cache,
            sources={source.name: source},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )

    try:
        yield build
    finally:
        await cache.close()


async def test_a_failed_source_is_still_failing_after_a_restart(service_for: ServiceFor) -> None:
    first = service_for(_Source("github", explode=True))
    assert (await first.sync_source("github")).outcome == "failed"

    restarted = service_for(_Source("github", explode=True))
    await restarted.restore_sync_states()

    status = (await restarted.source_status("github")).state
    assert status.last_error is not None and "KeyError" in status.last_error
    (card,) = await restarted.list_sources()
    assert card.health == "red"


async def test_a_good_sync_time_survives_a_restart_without_an_error(
    service_for: ServiceFor,
) -> None:
    source = _Source("notion", explode=False)
    assert (await service_for(source).sync_source("notion")).outcome == "ok"
    synced_at = source.sync_state().last_sync_at

    restarted = service_for(_Source("notion", explode=False))
    await restarted.restore_sync_states()

    status = (await restarted.source_status("notion")).state
    assert status.last_sync_at == synced_at
    assert status.last_error is None


async def test_a_later_good_sync_clears_the_stored_error(service_for: ServiceFor) -> None:
    source = _Source("azure", explode=True)
    svc = service_for(source)
    await svc.sync_source("azure")
    source._explode = False
    source._last_error = None
    assert (await svc.sync_source("azure")).outcome == "ok"

    restarted = service_for(_Source("azure", explode=False))
    await restarted.restore_sync_states()
    assert (await restarted.source_status("azure")).state.last_error is None


async def test_a_never_synced_source_restores_nothing(service_for: ServiceFor) -> None:
    svc = service_for(_Source("new", explode=False))
    await svc.restore_sync_states()
    status = (await svc.source_status("new")).state
    assert status.last_sync_at is None and status.last_error is None
