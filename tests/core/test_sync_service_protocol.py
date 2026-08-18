"""SyncService Protocol runtime checks.

Asserts both implementers — ``AggregatorService`` and
``SingleBackendSyncAdapter`` — structurally satisfy ``SyncService`` so
``_dispatch_sync`` can route through the protocol without isinstance branching.
"""

from __future__ import annotations

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.ports import SyncService
from notesmcp.core.services import ItemService
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.routes.backends import SingleBackendSyncAdapter
from tests.core.fake_adapter import FakeAdapter


@pytest.mark.asyncio
async def test_aggregator_service_satisfies_sync_service(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        svc = AggregatorService(
            cache=cache,
            sources={},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        assert isinstance(svc, SyncService)
    finally:
        await cache.close()


def test_single_backend_sync_adapter_satisfies_sync_service() -> None:
    fake = FakeAdapter()
    svc = ItemService(adapter=fake)
    adapter = SingleBackendSyncAdapter(svc, fake)
    assert isinstance(adapter, SyncService)
