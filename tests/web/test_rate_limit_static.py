"""Static files do not spend the per-client API budget; the API limit stays."""

from __future__ import annotations

from veloce import TestClient


def test_static_files_are_not_rate_limited_and_do_not_spend_the_budget(client: TestClient) -> None:
    first = client.get("/api/v1/nav/about")
    before = int(first.headers["x-ratelimit-remaining"])
    for _ in range(650):
        r = client.get("/static/ds.css")
        assert r.status_code == 200
        assert "x-ratelimit-remaining" not in r.headers
    after = int(client.get("/api/v1/nav/about").headers["x-ratelimit-remaining"])
    assert after == before - 1


def test_the_api_is_still_limited(client: TestClient) -> None:
    statuses = {client.get("/api/v1/nav/about").status_code for _ in range(620)}
    assert 429 in statuses


def test_health_is_not_limited(client: TestClient) -> None:
    for _ in range(620):
        client.get("/api/v1/nav/about")
    assert client.get("/healthz").status_code == 200
