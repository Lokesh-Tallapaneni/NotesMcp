"""Endpoints that only make sense with the multi-source aggregator refuse a single backend."""

from __future__ import annotations

import pytest
from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"

CALLS: list[tuple[str, str, dict[str, object] | None]] = [
    ("GET", f"/api/v1/items/{ID}/history", None),
    ("GET", f"/api/v1/items/{ID}/comments", None),
    ("PATCH", f"/api/v1/items/{ID}", {"archived": False}),
    ("GET", f"/api/v1/items/{ID}/relationships", None),
    ("POST", "/api/v1/queries/get-items", {"ids": [ID]}),
    ("POST", "/api/v1/queries/find-by-external", {"source": "github", "external_id": "a/b#1"}),
    ("POST", "/api/v1/queries/summarize", {"group_by": ["source"]}),
    ("GET", "/api/v1/queries/stats", None),
    ("POST", "/api/v1/tags/manage", {"action": "delete", "name": "x"}),
]


@pytest.mark.parametrize(("method", "path", "body"), CALLS, ids=lambda v: str(v)[:40])
def test_a_single_backend_gets_not_aggregator(
    method: str, path: str, body: dict[str, object] | None
) -> None:
    single = TestClient(create_app(service=ItemService(adapter=FakeAdapter())))
    r = (
        single.request(method, path, json=body, headers=H)
        if body is not None
        else single.request(method, path, headers=H)
    )
    assert r.status_code == 400 and r.json()["code"] == "not_aggregator"


@pytest.mark.parametrize(("method", "path", "body"), CALLS[4:], ids=lambda v: str(v)[:40])
def test_the_aggregator_serves_the_same_endpoints(
    client: TestClient,  # noqa: F811
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    r = (
        client.request(method, path, json=body, headers=H)
        if body is not None
        else client.request(method, path, headers=H)
    )
    assert r.status_code != 400 or r.json().get("code") != "not_aggregator"
