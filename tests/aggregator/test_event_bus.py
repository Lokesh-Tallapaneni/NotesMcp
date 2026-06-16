"""AggregatorService event bus — publish, subscribe, slow-subscriber semantics."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import (
    MAX_SSE_SUBSCRIBERS,
    SSE_QUEUE_MAXSIZE,
    AggregatorService,
)
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.credentials.store import CredentialStore


async def _build_service() -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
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
async def test_publish_to_no_subscribers_noop() -> None:
    svc = await _build_service()
    await svc.publish_event({"type": "noop"})
    # Reaching this line without raising is the assertion.


@pytest.mark.asyncio
async def test_subscribe_receives_published_events() -> None:
    svc = await _build_service()
    async with svc.subscribe_events() as q:
        await svc.publish_event({"type": "a", "n": 1})
        await svc.publish_event({"type": "b", "n": 2})
        first = await asyncio.wait_for(q.get(), timeout=0.5)
        second = await asyncio.wait_for(q.get(), timeout=0.5)
    assert first == {"type": "a", "n": 1}
    assert second == {"type": "b", "n": 2}


@pytest.mark.asyncio
async def test_unsubscribe_removes_from_set() -> None:
    svc = await _build_service()
    assert len(svc._event_subscribers) == 0
    async with svc.subscribe_events():
        assert len(svc._event_subscribers) == 1
    assert len(svc._event_subscribers) == 0


@pytest.mark.asyncio
async def test_slow_subscriber_does_not_block_publish(
    caplog: pytest.LogCaptureFixture,
) -> None:
    svc = await _build_service()
    async with svc.subscribe_events() as q:
        for i in range(SSE_QUEUE_MAXSIZE):
            await svc.publish_event({"type": "fill", "i": i})
        # Queue is full; the next publish must not block — and must log.
        caplog.clear()
        with caplog.at_level("WARNING"):
            await asyncio.wait_for(svc.publish_event({"type": "overflow"}), timeout=0.5)
        assert any("sse_subscriber_slow" in r.message for r in caplog.records)
        assert q.qsize() == SSE_QUEUE_MAXSIZE


@pytest.mark.asyncio
async def test_subscribe_refuses_beyond_max_subscribers() -> None:
    """Bug 8: a subscriber flood beyond MAX_SSE_SUBSCRIBERS must be refused."""
    svc = await _build_service()
    # Fill the slot table to the cap.
    queues = []
    cms = [svc.subscribe_events() for _ in range(MAX_SSE_SUBSCRIBERS)]
    try:
        for cm in cms:
            queues.append(await cm.__aenter__())
        assert len(svc._event_subscribers) == MAX_SSE_SUBSCRIBERS
        with pytest.raises(AdapterError):
            async with svc.subscribe_events():
                pass
    finally:
        for cm in cms:
            await cm.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_publish_fans_out_to_multiple_subscribers() -> None:
    svc = await _build_service()
    async with svc.subscribe_events() as a, svc.subscribe_events() as b:
        await svc.publish_event({"type": "broadcast"})
        ev_a: dict[str, Any] = await asyncio.wait_for(a.get(), timeout=0.5)
        ev_b: dict[str, Any] = await asyncio.wait_for(b.get(), timeout=0.5)
    assert ev_a == ev_b == {"type": "broadcast"}
