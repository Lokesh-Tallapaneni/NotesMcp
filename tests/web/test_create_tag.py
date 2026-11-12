"""POST /api/v1/tags/create: an unused tag that exists before any item carries it."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _tags(client: TestClient) -> dict[str, int]:  # noqa: F811
    body = client.post("/api/v1/tags/list", json={}, headers=H).json()
    return {t["name"]: t["item_count"] for t in body["tags"]}


def test_a_new_tag_exists_with_no_items(client: TestClient) -> None:  # noqa: F811
    r = client.post("/api/v1/tags/create", json={"name": "Errand"}, headers=H)
    assert r.status_code == 200 and r.json() == {"name": "errand", "created": True}
    assert _tags(client) == {"errand": 0}


def test_creating_an_existing_tag_is_harmless_and_says_so(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/tags/create", json={"name": "ops"}, headers=H)
    again = client.post("/api/v1/tags/create", json={"name": "  OPS "}, headers=H).json()
    assert again == {"name": "ops", "created": False}
    assert list(_tags(client)) == ["ops"]


def test_the_tag_can_then_be_put_on_an_item(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/tags/create", json={"name": "later"}, headers=H)
    made = client.post("/api/v1/items", json={"title": "T", "tags": ["later"]}, headers=H).json()[
        "id"
    ]
    assert made and _tags(client)["later"] == 1


@pytest.mark.parametrize("name", ["", "   "])
def test_an_empty_name_is_rejected_and_nothing_is_created(client: TestClient, name: str) -> None:  # noqa: F811
    r = client.post("/api/v1/tags/create", json={"name": name}, headers=H)
    assert r.status_code in {400, 422} and _tags(client) == {}


def test_a_read_only_key_cannot_create_tags(client: TestClient) -> None:  # noqa: F811
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    r = client.post(
        "/api/v1/tags/create",
        json={"name": "nope"},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403 and _tags(client) == {}
