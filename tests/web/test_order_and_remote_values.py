"""A bad order_by, order or remote is a 422 in the app's own error shape, naming the field."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
FIND = "/api/v1/queries/find-items"
SEARCH = "/api/v1/queries/search"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.mark.parametrize(
    ("path", "field"),
    [
        (f"{FIND}?order_by=colour", "order_by"),
        (f"{FIND}?order=sideways", "order"),
        (f"{SEARCH}?q=x&remote=sometimes", "remote"),
        (f"{SEARCH}?q=x&sort=colour", "sort"),
    ],
)
def test_a_bad_value_is_refused_naming_the_field(client: TestClient, path: str, field: str) -> None:
    answer = client.get(path, headers=H)
    assert answer.status_code == 422
    body = answer.json()
    assert body["code"] == "validation" and body["details"]["field"] == field


@pytest.mark.parametrize("remote", ["auto", "off", "always"])
def test_search_takes_every_remote_mode(client: TestClient, remote: str) -> None:
    assert client.get(f"{SEARCH}?q=x&remote={remote}", headers=H).status_code == 200


@pytest.mark.parametrize(("key", "value"), [("order_by", "colour"), ("order", "sideways")])
def test_a_bulk_query_refuses_a_bad_order_naming_the_field(
    client: TestClient, key: str, value: str
) -> None:
    body = {"action": "archive", "query": {key: value}}
    answer = client.post("/api/v1/items/bulk", json=body, headers=H)
    assert answer.status_code == 422
    assert answer.json()["code"] == "validation" and answer.json()["details"]["field"] == key
