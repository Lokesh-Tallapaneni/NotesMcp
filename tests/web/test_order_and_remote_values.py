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


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.mark.parametrize(
    ("query", "field"),
    [
        ("order_by=colour", "order_by"),
        ("order=sideways", "order"),
        ("text=x&remote=sometimes", "remote"),
        ("remote=sometimes", "remote"),
    ],
)
def test_find_items_refuses_a_bad_value_naming_the_field(
    client: TestClient, query: str, field: str
) -> None:
    answer = client.get(f"{FIND}?{query}", headers=H)
    assert answer.status_code == 422
    body = answer.json()
    assert body["code"] == "validation" and body["details"]["field"] == field


@pytest.mark.parametrize("remote", ["auto", "off", "always"])
def test_find_items_takes_every_remote_mode(client: TestClient, remote: str) -> None:
    assert client.get(f"{FIND}?text=x&remote={remote}", headers=H).status_code == 200


@pytest.mark.parametrize(("key", "value"), [("order_by", "colour"), ("order", "sideways")])
def test_a_bulk_query_refuses_a_bad_order_naming_the_field(
    client: TestClient, key: str, value: str
) -> None:
    body = {"action": "archive", "query": {key: value}}
    answer = client.post("/api/v1/bulk/apply", json=body, headers=H)
    assert answer.status_code == 422
    assert answer.json()["code"] == "validation" and answer.json()["details"]["field"] == key
