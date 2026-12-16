"""Saved Tasks views (scope tasks): named filter and grouping choices."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
STATE = {
    "tab": "overdue",
    "group": "status",
    "order": "due",
    "mine": True,
    "showDone": False,
    "q": "pay",
}


def _views(client: TestClient) -> list[dict]:  # noqa: F811
    return client.get("/api/v1/saved-views?scope=tasks", headers=H).json()["items"]


def test_no_views_exist_at_first(client: TestClient) -> None:  # noqa: F811
    assert _views(client) == []


def test_a_saved_view_keeps_its_name_and_state(client: TestClient) -> None:  # noqa: F811
    r = client.post(
        "/api/v1/saved-views",
        json={"scope": "tasks", "name": " Sprint ", "state": STATE},
        headers=H,
    )
    assert r.status_code == 201
    [view] = _views(client)
    assert view["name"] == "Sprint" and view["state"] == STATE and view["id"] == r.json()["id"]


def test_unknown_keys_are_refused_not_stored(client: TestClient) -> None:  # noqa: F811
    r = client.post(
        "/api/v1/saved-views",
        json={"scope": "tasks", "name": "A", "state": {"tab": "all", "evil": "<script>"}},
        headers=H,
    )
    assert r.status_code == 422 and r.json()["details"]["field"] == "state.evil"
    assert _views(client) == []


def test_a_duplicate_name_is_a_conflict_even_in_another_case(client: TestClient) -> None:  # noqa: F811
    client.post(
        "/api/v1/saved-views", json={"scope": "tasks", "name": "Sprint", "state": STATE}, headers=H
    )
    r = client.post(
        "/api/v1/saved-views", json={"scope": "tasks", "name": "sprint", "state": STATE}, headers=H
    )
    assert r.status_code == 409 and len(_views(client)) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"scope": "tasks", "name": "  ", "state": {}},
        {"scope": "tasks", "name": "x" * 61, "state": {}},
        {"scope": "tasks", "name": "ok", "state": {"tab": "nonsense"}},
        {"scope": "tasks", "name": "ok", "state": {"group": 3}},
        {"scope": "tasks", "name": "ok", "state": {"mine": "yes"}},
        {"scope": "tasks", "name": "ok", "state": {"q": "x" * 201}},
    ],
)
def test_invalid_views_are_rejected_and_not_stored(client: TestClient, payload: dict) -> None:  # noqa: F811
    r = client.post("/api/v1/saved-views", json=payload, headers=H)
    assert r.status_code in {400, 422} and _views(client) == []


def test_deleting_removes_the_view_and_a_repeat_is_404(client: TestClient) -> None:  # noqa: F811
    made = client.post(
        "/api/v1/saved-views", json={"scope": "tasks", "name": "Gone", "state": {}}, headers=H
    ).json()["id"]
    assert client.delete(f"/api/v1/saved-views/{made}", headers=H).status_code == 204
    assert _views(client) == []
    assert client.delete(f"/api/v1/saved-views/{made}", headers=H).status_code == 404


def test_the_number_of_views_is_capped(client: TestClient) -> None:  # noqa: F811
    for i in range(30):
        assert (
            client.post(
                "/api/v1/saved-views",
                json={"scope": "tasks", "name": f"v{i}", "state": {}},
                headers=H,
            ).status_code
            == 201
        )
    assert client.post(
        "/api/v1/saved-views",
        json={"scope": "tasks", "name": "one-too-many", "state": {}},
        headers=H,
    ).status_code in {400, 422}


def test_a_read_only_key_can_list_but_not_change_views(client: TestClient) -> None:  # noqa: F811
    made = client.post(
        "/api/v1/saved-views", json={"scope": "tasks", "name": "Keep", "state": {}}, headers=H
    ).json()["id"]
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    reader = {**H, "Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/saved-views?scope=tasks", headers=reader).status_code == 200
    assert (
        client.post(
            "/api/v1/saved-views",
            json={"scope": "tasks", "name": "No", "state": {}},
            headers=reader,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/saved-views/{made}", headers=reader).status_code == 403
    assert len(_views(client)) == 1


@pytest.mark.parametrize("state", [[1], "tab=today", 5, None])
def test_a_state_that_is_not_an_object_is_refused_and_nothing_is_stored(
    client: TestClient,  # noqa: F811
    state: object,
) -> None:
    r = client.post(
        "/api/v1/saved-views", json={"scope": "tasks", "name": "Bad", "state": state}, headers=H
    )
    assert r.status_code == 422
    assert _views(client) == []


def test_an_empty_object_state_is_still_a_valid_view(client: TestClient) -> None:  # noqa: F811
    r = client.post(
        "/api/v1/saved-views", json={"scope": "tasks", "name": "Everything", "state": {}}, headers=H
    )
    assert r.status_code == 201
    assert _views(client)[0]["state"] == {}


def _save(client: TestClient, name: str) -> str:  # noqa: F811
    r = client.post(
        "/api/v1/saved-views", json={"scope": "tasks", "name": name, "state": STATE}, headers=H
    )
    assert r.status_code == 201
    return str(r.json()["id"])


def test_a_view_can_be_renamed_and_keeps_its_choices(client: TestClient) -> None:  # noqa: F811
    view_id = _save(client, "Sprint")
    r = client.patch(f"/api/v1/saved-views/{view_id}", json={"name": " Late work "}, headers=H)
    assert r.status_code == 200 and r.json()["name"] == "Late work"
    [view] = _views(client)
    assert view["id"] == view_id and view["name"] == "Late work" and view["state"] == STATE


def test_renaming_to_another_views_name_is_a_conflict_in_any_case(client: TestClient) -> None:  # noqa: F811
    _save(client, "Sprint")
    other = _save(client, "Mine")
    r = client.patch(f"/api/v1/saved-views/{other}", json={"name": "SPRINT"}, headers=H)
    assert r.status_code == 409
    assert sorted(v["name"] for v in _views(client)) == ["Mine", "Sprint"]


def test_a_view_may_change_only_the_case_of_its_own_name(client: TestClient) -> None:  # noqa: F811
    view_id = _save(client, "sprint")
    r = client.patch(f"/api/v1/saved-views/{view_id}", json={"name": "Sprint"}, headers=H)
    assert r.status_code == 200 and _views(client)[0]["name"] == "Sprint"


@pytest.mark.parametrize("name", ["", "   ", "x" * 61])
def test_a_rename_needs_a_name_of_the_allowed_length(client: TestClient, name: str) -> None:  # noqa: F811
    view_id = _save(client, "Sprint")
    r = client.patch(f"/api/v1/saved-views/{view_id}", json={"name": name}, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == "name"


def test_renaming_a_view_that_is_gone_is_not_found(client: TestClient) -> None:  # noqa: F811
    r = client.patch("/api/v1/saved-views/nope", json={"name": "A"}, headers=H)
    assert r.status_code == 404
