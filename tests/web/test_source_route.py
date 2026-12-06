from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.registry import lookup
from notesmcp.web.app import create_app


async def _build_aggregator() -> AggregatorService:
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


def _build_app_client() -> TestClient:
    svc = asyncio.run(_build_aggregator())
    return TestClient(create_app(service=svc))


def test_get_api_sources_returns_card_list() -> None:
    c = _build_app_client()
    r = c.get("/api/v1/sources")
    assert r.status_code == 200
    body = r.json()
    assert "sources" in body
    assert any(card["name"] == "local" for card in body["sources"])


# ``/api/v1/sources/{name}/sync`` (web/api/backends.py) answers for registered remote providers
# and provider families only; any other name is a 404.
def test_post_api_sources_sync_unknown_returns_404() -> None:
    c = _build_app_client()
    r = c.post("/api/v1/sources/nope/sync")
    assert r.status_code == 404


def test_dashboard_sync_endpoint_is_gone() -> None:
    """The old dashboard's sync route was replaced by /api/v1/sources/sync."""
    c = _build_app_client()
    assert c.post("/api/v1/dashboard/sync").status_code == 404


def test_every_remote_provider_has_a_sync_and_status_route() -> None:
    names = [n for n in lookup.names() if n != "local"] + ["blob"]
    client = _build_app_client()
    for name in names:
        assert client.post(f"/api/v1/sources/{name}/sync").status_code != 404
        assert client.get(f"/api/v1/sources/{name}/sync-status").status_code != 404


@pytest.mark.parametrize("name", ["nope", "local"])
def test_a_name_that_is_no_remote_provider_has_no_sync_routes(name: str) -> None:
    client = _build_app_client()
    assert client.get(f"/api/v1/sources/{name}/sync-status").status_code == 404
    assert client.post(f"/api/v1/sources/{name}/sync").status_code == 404
