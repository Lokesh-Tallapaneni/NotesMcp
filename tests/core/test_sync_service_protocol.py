"""SyncService Protocol runtime checks.

Asserts ``AggregatorService`` structurally satisfies ``SyncService``.
"""

from __future__ import annotations

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.ports import SyncService
from notesmcp.credentials.store import CredentialStore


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
