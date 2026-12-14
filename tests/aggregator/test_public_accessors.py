"""AggregatorService public accessors — promoted underscored internals."""

from __future__ import annotations

import pytest

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache


async def _build_service() -> AggregatorService:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )


@pytest.mark.asyncio
async def test_cache_property_returns_held_unified_cache() -> None:
    svc = await _build_service()
    assert svc.cache is svc._cache
    assert isinstance(svc.cache, UnifiedCache)


@pytest.mark.asyncio
async def test_credential_store_property_returns_held_store() -> None:
    svc = await _build_service()
    assert svc.credential_store is svc._credential_store
    assert isinstance(svc.credential_store, CredentialStore)


@pytest.mark.asyncio
async def test_iter_sources_yields_name_provider_tuples() -> None:
    svc = await _build_service()
    pairs = list(svc.iter_sources())
    assert pairs, "expected at least one registered source"
    for name, provider in pairs:
        assert isinstance(name, str)
        # SourceProvider is a non-runtime-checkable Protocol; assert the
        # structural contract directly.
        assert hasattr(provider, "sync")
        assert hasattr(provider, "CREDENTIAL_SCHEMA")
    assert {n for n, _ in pairs} == set(svc._sources.keys())


@pytest.mark.asyncio
async def test_event_subscriber_count_tracks_subscribe_unsubscribe() -> None:
    svc = await _build_service()
    assert svc.event_subscriber_count() == 0
    async with svc.subscribe_events():
        assert svc.event_subscriber_count() == 1
        # Cross-check via the events collaborator's private set — same
        # source of truth event_subscriber_count() reads.
        assert svc.event_subscriber_count() == len(svc._events._subscribers)
    assert svc.event_subscriber_count() == 0


@pytest.mark.asyncio
async def test_close_closes_every_source_with_close() -> None:
    svc = await _build_service()

    closed: list[str] = []

    class _FakeSource:
        identity = ""

        def __init__(self, name: str) -> None:
            self._name = name

        async def close(self) -> None:
            closed.append(self._name)

    svc._sources["fake_a"] = _FakeSource("fake_a")  # type: ignore[assignment]
    svc._sources["fake_b"] = _FakeSource("fake_b")  # type: ignore[assignment]

    await svc.close()

    assert sorted(closed) == ["fake_a", "fake_b"]
