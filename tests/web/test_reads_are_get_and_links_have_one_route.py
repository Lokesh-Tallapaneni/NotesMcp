"""Reads answer on GET only; adding and removing a link is one consolidated route.

The nine ``/queries/*`` reads used to answer on POST as well as GET with the same function. Clients
send GET with a query string, and an MCP tool rides the GET, so the POST copies go.
``POST /links/manage`` takes an ``action`` like ``/dependencies/manage``; ``/links`` and
``/links/remove`` are gone.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}

READS = [
    ("today", {}),
    ("inbox", {}),
    ("review", {"since": "2020-01-01"}),
    ("ready-to-work", {}),
    ("stale-tasks", {}),
    ("recent-activity", {}),
    ("find-items", {"is_task": "true"}),
    ("search", {"text": "x"}),
    ("backend-info", {}),
]


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.mark.parametrize(("name", "params"), READS, ids=[n for n, _ in READS])
def test_a_read_answers_on_get(client: TestClient, name: str, params: dict[str, str]) -> None:
    r = client.get(f"/api/v1/queries/{name}", params=params, headers=H)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(("name", "params"), READS, ids=[n for n, _ in READS])
def test_a_read_no_longer_answers_on_post(
    client: TestClient, name: str, params: dict[str, str]
) -> None:
    r = client.post(f"/api/v1/queries/{name}", json=params, headers=H)
    assert r.status_code == 405, (r.status_code, r.text[:120])


@pytest.mark.parametrize("path", ["/api/v1/links", "/api/v1/links/remove"])
def test_the_single_purpose_link_routes_are_gone(client: TestClient, path: str) -> None:
    r = client.post(path, json={}, headers=H)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def _two_items(client: TestClient) -> tuple[str, str]:
    a = client.post("/api/v1/items", json={"title": "a"}, headers=H).json()["id"]
    b = client.post("/api/v1/items", json={"title": "b"}, headers=H).json()["id"]
    return a, b


def _manage(client: TestClient, **body: object) -> object:
    return client.post("/api/v1/links/manage", json=body, headers=H)


def test_one_route_adds_and_removes_a_link(client: TestClient) -> None:
    a, b = _two_items(client)
    added = _manage(client, action="add", from_item_id=a, to_item_id=b, link_type="references")
    assert added.status_code == 200, added.text
    assert added.json() == {
        "ok": True,
        "from_item_id": a,
        "to_item_id": b,
        "link_type": "references",
    }
    again = _manage(client, action="add", from_item_id=a, to_item_id=b, link_type="references")
    assert again.status_code == 200  # a repeated link is idempotent
    removed = _manage(client, action="remove", from_item_id=a, to_item_id=b, link_type="references")
    assert removed.json() == {"ok": True, "removed": True}
    nothing = _manage(client, action="remove", from_item_id=a, to_item_id=b, link_type="references")
    assert nothing.json() == {"ok": True, "removed": False}


def test_adding_a_link_without_a_type_uses_the_default(client: TestClient) -> None:
    a, b = _two_items(client)
    added = _manage(client, action="add", from_item_id=a, to_item_id=b)
    assert added.status_code == 200 and added.json()["link_type"]


def test_removing_a_link_needs_its_type(client: TestClient) -> None:
    a, b = _two_items(client)
    r = _manage(client, action="remove", from_item_id=a, to_item_id=b)
    assert r.status_code == 422, r.text
