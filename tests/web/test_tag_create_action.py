"""Creating a tag is an action of ``POST /tags/manage``; ``POST /tags/create`` is gone."""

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


def _create(client: TestClient, name: str):  # noqa: ANN202, F811
    return client.post("/api/v1/tags/manage", json={"action": "create", "name": name}, headers=H)


def test_the_single_purpose_route_is_gone(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "a real item"}, headers=H)
    r = client.post("/api/v1/tags/create", json={"name": "x"}, headers=H)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_a_new_tag_exists_with_no_items(client: TestClient) -> None:  # noqa: F811
    r = _create(client, "Errand")
    assert r.status_code == 200, r.text
    assert r.json()["action"] == "create" and r.json()["name"] == "errand"
    assert r.json()["changed"] is True
    assert _tags(client) == {"errand": 0}


def test_creating_an_existing_tag_is_harmless_and_says_so(client: TestClient) -> None:  # noqa: F811
    _create(client, "ops")
    again = _create(client, "  OPS ").json()
    assert again["name"] == "ops" and again["changed"] is False
    assert list(_tags(client)) == ["ops"]


@pytest.mark.parametrize("name", ["", "   "])
def test_an_empty_name_is_rejected_and_nothing_is_created(client: TestClient, name: str) -> None:  # noqa: F811
    r = _create(client, name)
    assert r.status_code in {400, 422} and _tags(client) == {}


def test_a_read_only_key_cannot_create_tags(client: TestClient) -> None:  # noqa: F811
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    r = client.post(
        "/api/v1/tags/manage",
        json={"action": "create", "name": "nope"},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403 and _tags(client) == {}
