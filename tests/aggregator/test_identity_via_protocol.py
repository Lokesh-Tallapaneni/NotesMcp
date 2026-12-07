"""The sync collaborator reads who we are on a source from SourceProvider.identity.

Pre-fix, the aggregator carried a hardcoded ``{source_name: settings_field}`` map
that drifted from the actual source list and required editing aggregator code
to add a new source. The Protocol now exposes ``identity: str``; each source
self-resolves and the aggregator is generic over the registry.
"""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore


class _FakeSource:
    name = "fake"
    is_remote = True

    def __init__(self, identity_value: str) -> None:
        self._identity = identity_value

    @property
    def identity(self) -> str:
        return self._identity


@pytest.mark.asyncio
async def test_identity_for_returns_provider_identity(tmp_path: Any) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        svc = AggregatorService(
            cache=cache,
            sources={"fake": _FakeSource("user-42")},  # type: ignore[dict-item]
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        assert svc._sync.identity_for("fake") == "user-42"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_identity_for_unknown_source_returns_empty(tmp_path: Any) -> None:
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
        assert svc._sync.identity_for("missing") == ""
    finally:
        await cache.close()
