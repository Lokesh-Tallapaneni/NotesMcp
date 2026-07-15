from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def _client() -> TestClient:
    svc = ItemService(adapter=FakeAdapter())
    return TestClient(create_app(service=svc))


async def _build_aggregator_with_mixed_items() -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    await cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="rollout local note",
        is_task=False,
    )
    await cache.upsert_item(
        id="G1",
        source="github",
        external_id="gh-1",
        title="rollout github issue",
        is_task=True,
    )
    return svc


def test_root_redirects_today() -> None:
    c = _client()
    r = c.get("/", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert r.headers["location"].endswith("/today")


# Legacy list routes now 307-redirect into /console (one triage template).
# These tests verify the redirect target is correct — the content lives
# in the console template + is exercised by tests/web/test_console_route.py.


def test_today_redirects_to_console() -> None:
    c = _client()
    r = c.get("/today", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert "/console" in r.headers["location"]
    assert "scope=today" in r.headers["location"]


def test_inbox_redirects_to_console() -> None:
    c = _client()
    r = c.get("/inbox", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert "scope=inbox" in r.headers["location"]


def test_search_redirects_to_console() -> None:
    c = _client()
    r = c.get("/search", params={"q": "anything"}, follow_redirects=False)
    assert r.status_code in (302, 307)
    assert "/console" in r.headers["location"]
    assert "q=anything" in r.headers["location"]


def test_search_route_accepts_source_query_param() -> None:
    svc = asyncio.run(_build_aggregator_with_mixed_items())
    c = TestClient(create_app(service=svc))
    r = c.get("/search", params={"q": "rollout", "source": "github"}, follow_redirects=False)
    assert r.status_code in (302, 307)
    loc = r.headers["location"]
    assert "source=github" in loc and "q=rollout" in loc


def test_search_route_default_returns_all_sources() -> None:
    svc = asyncio.run(_build_aggregator_with_mixed_items())
    c = TestClient(create_app(service=svc))
    r = c.get("/search", params={"q": "rollout"}, follow_redirects=False)
    assert r.status_code in (302, 307)
    # No source param → console shows all sources by default.
    assert "source=" not in r.headers["location"]
