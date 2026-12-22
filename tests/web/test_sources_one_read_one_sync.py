"""Sources: one read route (list, status, live health) and one sync route.

``GET /sources`` takes ``detail`` (summary, status or health) and ``name``; ``POST /sources/sync``
takes an optional ``source`` and a ``wait`` flag. The routes that did the same work are gone:
``/sources/list``, ``/sources/status``, ``/sources/health-check``, ``/sources/backend-status``,
``/sources/sync-all``, ``/sources/sync-all/wait``, ``/sources/sync-source`` and ``POST /sources``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.app import create_app
from tests.aggregator.test_service import _NoopSource
from tests.databases import make_cache
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}

REMOVED = [
    ("post", "/api/v1/sources/list"),
    ("post", "/api/v1/sources/status"),
    ("post", "/api/v1/sources/health-check"),
    ("post", "/api/v1/sources/sync-all"),
    ("post", "/api/v1/sources/sync-all/wait"),
    ("post", "/api/v1/sources/sync-source"),
    ("post", "/api/v1/sources"),
    ("get", "/api/v1/sources/backend-status"),
]


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.mark.parametrize(("method", "path"), REMOVED, ids=[f"{m} {p}" for m, p in REMOVED])
def test_the_routes_that_did_the_same_work_are_gone(
    client: TestClient, method: str, path: str
) -> None:
    r = getattr(client, method)(path, headers=H, **({"json": {}} if method == "post" else {}))
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_the_summary_is_the_default_read(client: TestClient) -> None:
    r = client.get("/api/v1/sources", headers=H)
    assert r.status_code == 200, r.text
    assert [s["name"] for s in r.json()["items"]] == ["local"]


def test_one_source_is_read_by_name(client: TestClient) -> None:
    r = client.get("/api/v1/sources/local", headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "local" and "items_total" in r.json()


def test_a_live_ping_is_one_flag_on_the_source_read(client: TestClient) -> None:
    cached = client.get("/api/v1/sources/local", headers=H).json()
    assert cached["live"] is None
    r = client.get("/api/v1/sources/local?live=true", headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "local" and r.json()["live"]["healthy"] is True
    assert "latency_ms" in r.json()["live"]
    assert client.get("/api/v1/sources/local/health", headers=H).status_code == 404


@pytest.mark.parametrize("path", ["/api/v1/sources/nosuch", "/api/v1/sources/nosuch?live=true"])
def test_an_unknown_source_is_not_found(client: TestClient, path: str) -> None:
    r = client.get(path, headers=H)
    assert r.status_code == 404 and r.json()["code"] == "unknown_source", r.text[:160]


@pytest.mark.parametrize("path", ["/api/v1/sources/github", "/api/v1/sources/github?live=true"])
def test_a_known_source_that_is_not_set_up_is_a_conflict(client: TestClient, path: str) -> None:
    r = client.get(path, headers=H)
    assert r.status_code == 409 and r.json()["code"] == "source_not_configured", r.text[:160]


def test_one_route_syncs_everything_or_one_source(client: TestClient) -> None:
    everything = client.post("/api/v1/sources/sync", json={}, headers=H)
    assert everything.status_code == 200, everything.text
    assert "results" in everything.json()
    one = client.post("/api/v1/sources/sync", json={"source": "local"}, headers=H)
    assert one.status_code == 200 and "local" in one.json()["results"]


def test_syncing_an_unknown_source_is_not_found(client: TestClient) -> None:
    r = client.post("/api/v1/sources/sync", json={"source": "nosuch"}, headers=H)
    assert r.status_code == 404 and r.json()["code"] == "unknown_source", r.text[:160]


def test_syncing_a_source_that_is_not_set_up_is_a_conflict(client: TestClient) -> None:
    r = client.post("/api/v1/sources/sync", json={"source": "github"}, headers=H)
    assert r.status_code == 409 and r.json()["code"] == "source_not_configured", r.text[:160]


def _client_with_stuck_source() -> TestClient:
    stuck = _NoopSource("github")
    stuck.gate = asyncio.Event()  # never set: the sync never finishes

    async def build() -> AggregatorService:
        cache = make_cache(":memory:")
        await cache.open()
        await cache.migrate()
        return AggregatorService(
            cache=cache,
            sources={"github": stuck},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )

    return TestClient(create_app(service=asyncio.run(build())))


def test_wait_false_answers_at_once_with_the_sync_still_running() -> None:
    client = _client_with_stuck_source()
    r = client.post("/api/v1/sources/sync", json={"source": "github", "wait": False}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["results"]["github"]["outcome"] == "running"


def test_syncing_everything_in_the_background_names_each_source_running() -> None:
    # It answered a made-up "all" key, which read like a source called all.
    client = _client_with_stuck_source()
    r = client.post("/api/v1/sources/sync", json={"wait": False}, headers=H)
    assert r.status_code == 200, r.text
    assert set(r.json()["results"]) == {"github"}
    assert r.json()["results"]["github"]["outcome"] == "running"


def test_a_sync_needs_an_admin_key(client: TestClient) -> None:
    from notesmcp.security import api_keys as ak

    token = asyncio.run(ak.mint(client.app.state.service.cache, label="w", scope="write")).token
    r = client.post(
        "/api/v1/sources/sync", json={}, headers={**H, "Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 403


def test_a_source_fact_has_one_name_in_the_card_and_the_status(client: TestClient) -> None:
    card = client.get("/api/v1/sources", headers=H).json()["items"][0]
    status = client.get(f"/api/v1/sources/{card['name']}", headers=H).json()
    assert {"items_total", "error"} <= set(card) & set(status)
    assert not {"items_cached", "last_error"} & set(status)


def test_a_remote_source_that_has_never_synced_says_so() -> None:
    client = _client_with_stuck_source()
    cards = client.get("/api/v1/sources", headers=H).json()["items"]
    assert [(c["name"], c["state"]) for c in cards] == [("github", "never_synced")]
    counts = client.get("/api/ui/nav/counts", headers=H).json()
    assert counts["sources"][0]["state"] == "never_synced"


def test_the_local_source_is_ok_without_ever_syncing(client: TestClient) -> None:
    cards = client.get("/api/v1/sources", headers=H).json()["items"]
    assert [(c["name"], c["state"]) for c in cards] == [("local", "ok")]
