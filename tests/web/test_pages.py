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


def test_today_renders() -> None:
    c = _client()
    r = c.get("/today")
    assert r.status_code == 200
    assert "Today" in r.text


def test_inbox_renders() -> None:
    c = _client()
    r = c.get("/inbox")
    assert r.status_code == 200


def test_search_renders() -> None:
    c = _client()
    r = c.get("/search", params={"q": "anything"})
    assert r.status_code == 200


def test_search_route_accepts_source_query_param() -> None:
    svc = asyncio.run(_build_aggregator_with_mixed_items())
    c = TestClient(create_app(service=svc))
    r = c.get("/search", params={"q": "rollout", "source": "github"})
    assert r.status_code == 200
    assert "rollout github issue" in r.text
    assert "rollout local note" not in r.text


def test_search_route_default_returns_all_sources() -> None:
    svc = asyncio.run(_build_aggregator_with_mixed_items())
    c = TestClient(create_app(service=svc))
    r = c.get("/search", params={"q": "rollout"})
    assert r.status_code == 200
    assert "rollout github issue" in r.text
    assert "rollout local note" in r.text
