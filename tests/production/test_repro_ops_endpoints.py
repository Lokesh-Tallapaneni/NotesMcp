"""Reproductions for production-deployment-plan P8 (probes, metrics) and P2 (stdio sync)."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.config import Settings
from notesmcp.security import api_keys as ak
from tests._trust import apply_switches


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_REQUIRE_AUTH", raising=False)


def test_p8_healthz_is_a_liveness_probe(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert set(r.json()) == {"status", "instance_id", "api_revision", "server_version"}


def test_p8_readyz_reports_database_and_source_counts(client: TestClient) -> None:
    r = client.get("/readyz")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert set(body["sources"]) == {"ok", "stale", "failing", "never_synced", "not_configured"}


def test_p8_readyz_is_503_when_the_database_is_unavailable(client: TestClient) -> None:
    service = client.app.state.service
    asyncio.run(service.cache.close())
    r = client.get("/readyz")
    assert r.status_code == 503
    assert r.json()["database"] == "unavailable"


def test_p8_metrics_expose_sync_lag_and_item_counts(client: TestClient) -> None:
    text = client.get("/metrics").text
    assert "notesmcp_source_items_cached" in text
    assert "notesmcp_source_last_sync_age_seconds" in text
    assert "notesmcp_sse_subscribers" in text
    assert "http_request_duration_seconds" in text or "http_requests_total" in text


def test_metrics_count_a_failing_hook_by_name(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = client.app.state.service

    async def broken(item_id: str, body: str) -> None:
        raise RuntimeError("index unavailable")

    monkeypatch.setattr(service._writes, "refresh_wikilinks", broken)
    r = client.post("/api/v1/items", json={"title": "Trip", "body": "See [[Budget]]."})
    assert r.status_code == 201, r.text
    assert 'notesmcp_hook_failures{hook="wikilinks_on_write"} 1.0' in client.get("/metrics").text


def test_metrics_count_a_repeating_task_whose_next_copy_could_not_be_made(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The completion stands, so a lost follow-up would end the series without a trace."""
    service = client.app.state.service
    task = client.post("/api/v1/items", json={"title": "Water plants", "is_task": True}).json()
    assert client.patch(f"/api/v1/items/{task['id']}", json={"repeat": "daily"}).status_code == 200

    async def full_disk(item_id: str, next_id: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(service.cache, "record_spawn", full_disk)
    done = client.patch(f"/api/v1/items/{task['id']}", json={"done": True})
    assert done.status_code == 200, done.text
    assert "notesmcp_repeat_follow_up_failures 1.0" in client.get("/metrics").text


def test_p8_metrics_require_a_key_in_production_mode(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="prom")).token
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    apply_switches(client.app)
    assert client.get("/metrics").status_code == 401
    ok = client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    # Probes stay open so load balancers and uptime monitors need no secret.
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200


def test_p2_stdio_background_sync_can_be_turned_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_STDIO_BACKGROUND_SYNC", raising=False)
    assert Settings().stdio_background_sync is True
    monkeypatch.setenv("NOTESMCP_STDIO_BACKGROUND_SYNC", "0")
    assert Settings().stdio_background_sync is False


async def test_p2_stdio_skips_the_sync_loop_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp import entrypoint

    started: list[str] = []

    class _Svc(entrypoint.AggregatorService):  # type: ignore[misc]
        def __init__(self) -> None:  # no real wiring needed
            pass

        def start_background_sync(self) -> None:
            started.append("sync")

    svc = _Svc()
    entrypoint.maybe_start_stdio_sync(svc, Settings(stdio_background_sync=False))
    assert started == []
    entrypoint.maybe_start_stdio_sync(svc, Settings(stdio_background_sync=True))
    assert started == ["sync"]
