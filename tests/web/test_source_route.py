from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.registry import lookup
from notesmcp.web.app import create_app
from tests.databases import make_cache


async def _build_aggregator() -> AggregatorService:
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


def _build_app_client() -> TestClient:
    svc = asyncio.run(_build_aggregator())
    return TestClient(create_app(service=svc))


def test_get_api_sources_returns_card_list() -> None:
    c = _build_app_client()
    r = c.get("/api/v1/sources")
    assert r.status_code == 200
    body = r.json()
    assert body["next_cursor"] is None and body["total"] == len(body["items"])
    assert any(card["name"] == "local" for card in body["items"])


# ``POST /api/v1/sources/sync`` syncs every source or the one named; a name no source has is a
# 404 that names it (not the 404 of a route that does not exist).
def test_post_api_sources_sync_unknown_returns_404() -> None:
    c = _build_app_client()
    r = c.post("/api/v1/sources/sync", json={"source": "nope"})
    assert r.status_code == 404 and "nope" in r.json()["message"]


def test_dashboard_sync_endpoint_is_gone() -> None:
    """The old dashboard's sync route was replaced by /api/v1/sources/sync."""
    c = _build_app_client()
    assert c.post("/api/v1/dashboard/sync").status_code == 404


def test_every_provider_answers_on_its_resource() -> None:
    client = _build_app_client()
    for name in lookup.names():
        assert client.get(f"/api/v1/sources/{name}").status_code != 404, name


def test_an_unknown_source_is_a_404() -> None:
    assert _build_app_client().get("/api/v1/sources/nope").status_code == 404


@pytest.mark.parametrize("name", ["github", "local"])
def test_the_per_source_sync_routes_are_gone(name: str) -> None:
    client = _build_app_client()
    assert client.get(f"/api/v1/sources/{name}/sync-status").status_code in {404, 405}
    assert client.post(f"/api/v1/sources/{name}/sync").status_code in {404, 405}
