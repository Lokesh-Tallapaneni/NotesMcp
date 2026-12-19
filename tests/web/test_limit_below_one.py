"""``limit`` below 1 is a 422 on every GET route that takes it, never quietly treated as 1.

Walks the live OpenAPI description, so a list route added later is covered.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.security.settings_auth import SettingsAuthMiddleware
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    svc = asyncio.run(_build_aggregator())
    yield TestClient(create_app(service=svc))


def _limited_routes(client: TestClient) -> list[tuple[str, dict[str, str]]]:
    spec: dict[str, Any] = client.get("/openapi.json").json()
    out = []
    for path, ops in spec["paths"].items():
        get = ops.get("get")
        if not get or not path.startswith("/api/v1/"):
            continue
        params = get.get("parameters", [])
        if not any(p["name"] == "limit" and p["in"] == "query" for p in params):
            continue
        filled = {p["name"]: "x" for p in params if p["in"] == "path"}
        url = path.format(**filled) if filled else path
        required = {p["name"]: "x" for p in params if p["in"] == "query" and p.get("required")}
        out.append((url, required))
    return out


def test_some_routes_take_a_limit(client: TestClient) -> None:
    assert len(_limited_routes(client)) >= 10


def test_limit_zero_is_refused_everywhere(client: TestClient) -> None:
    accepted = []
    for url, required in _limited_routes(client):
        r = client.get(url, params={**required, "limit": "0"}, headers=H)
        # The limit is checked before any lookup, so a made-up id still gets the 422; only the
        # sign-in gate in front of Settings (and the keys it manages) answers first.
        if r.status_code == 401 and SettingsAuthMiddleware.guards(url):
            continue
        if r.status_code != 422 or r.json()["code"] != "validation":
            accepted.append((url, r.status_code))
    assert accepted == [], "; ".join(f"{u} {s}" for u, s in accepted)
