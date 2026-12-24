"""GET /api/v1/events — SSE content-type, connect frame, event passthrough."""

from __future__ import annotations

import asyncio
import json

import pytest
from veloce import TestClient

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.app import create_app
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


def test_sse_endpoint_registered() -> None:
    """The /api/v1/events route is mounted and visible to the router."""
    svc = asyncio.run(_build_service())
    app = create_app(service=svc)
    # url_map is the source of truth for what Veloce will resolve at request time.
    rules = "\n".join(str(r) for r in app.url_map)
    assert "/api/v1/events" in rules
    assert "/webhooks/" in rules


def test_sse_emits_event_after_publish() -> None:
    """A direct publish_event surfaces on a connected subscriber."""
    svc = asyncio.run(_build_service())

    async def _drive() -> dict[str, object]:
        async with svc.subscribe_events() as q:
            await svc.publish_event({"type": "assigned_delta", "source": "github", "added": ["1"]})
            event = await asyncio.wait_for(q.get(), timeout=0.5)
        return event

    event = asyncio.run(_drive())
    assert event["type"] == "assigned_delta"
    assert event["source"] == "github"
    assert event["added"] == ["1"]


@pytest.mark.asyncio
async def test_sse_payload_is_json_for_each_event() -> None:
    """publish_event payloads must remain JSON-serializable end-to-end."""
    svc = await _build_service()
    payload = {"type": "assigned_delta", "source": "github", "added": ["1", "2"]}
    async with svc.subscribe_events() as q:
        await svc.publish_event(payload)
        event = await asyncio.wait_for(q.get(), timeout=0.5)
    assert json.loads(json.dumps(event)) == {**payload, "seq": 1}


def test_sse_route_returns_503_when_subscriber_ceiling_reached() -> None:
    """An over-cap client must see a clean 503 instead of a broken stream."""
    from notesmcp.aggregator.events import SUBSCRIBER_RETRY_AFTER_SECS
    from notesmcp.aggregator.service import MAX_SSE_SUBSCRIBERS

    svc = asyncio.run(_build_service())
    # Saturate the subscriber set directly — using `subscribe_events` would
    # require keeping the contexts alive for the duration of the request.
    for _ in range(MAX_SSE_SUBSCRIBERS):
        svc._events._subscribers.add(asyncio.Queue(maxsize=1))
    c = TestClient(create_app(service=svc))
    r = c.get("/api/v1/events")
    assert r.status_code == 503
    body = r.json()
    assert body["code"] == "too_many_subscribers"
    # The domain error's own words and details, through the global handler (S3-04).
    assert body["message"].endswith("try again shortly")
    assert body["details"]["retry_after"] == int(r.headers["retry-after"])
    assert body["details"] == {
        "max": MAX_SSE_SUBSCRIBERS,
        "retry_after": SUBSCRIBER_RETRY_AFTER_SECS,
    }
    assert int(r.headers["retry-after"]) > 0
