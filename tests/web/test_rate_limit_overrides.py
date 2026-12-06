"""Every rate-limit override names a route that exists, and the sync route is limited."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.web import app as app_module
from notesmcp.web.api import backends
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

_SYNC = "/api/v1/sources/sync"


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(service=asyncio.run(_build_aggregator())))


def test_every_override_key_is_a_registered_route(client: TestClient) -> None:
    registered = set(client.get("/openapi.json").json()["paths"])
    stale = sorted(k for k in app_module._RATE_LIMIT_OVERRIDES if k not in registered)
    assert stale == []


def test_the_sync_route_has_its_own_limit(client: TestClient) -> None:
    limit = app_module._RATE_LIMIT_OVERRIDES[_SYNC]
    assert limit.limit == 10


def _is_sync_or_webhook(path: str) -> bool:
    return path.endswith(("/sync", "/sync-status")) or path.startswith("/webhooks/")


def test_every_sync_and_webhook_route_has_its_own_limit(client: TestClient) -> None:
    paths = [p for p in client.get("/openapi.json").json()["paths"] if _is_sync_or_webhook(p)]
    assert paths, "no sync or webhook route found"
    assert sorted(p for p in paths if p not in app_module._RATE_LIMIT_OVERRIDES) == []


def test_a_new_backend_sync_route_gets_a_limit_without_an_app_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(backends, "BACKENDS", (*backends.BACKENDS, "newsource"))
    limits = app_module._backend_sync_limits()
    assert "/api/v1/sources/newsource/sync" in limits
    assert "/api/v1/sources/newsource/sync-status" in limits
