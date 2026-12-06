"""The framework's own request validation answers in the app's error shape."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def test_a_wrong_body_value_is_code_message_and_details(client: TestClient) -> None:  # noqa: F811
    r = client.post("/api/v1/projects/manage", json={"action": 5}, headers=H)
    assert r.status_code == 422
    body = r.json()
    assert set(body) == {"code", "message", "details"}
    assert body["code"] == "validation"
    assert body["message"].startswith("action: ")
    assert body["details"]["field"] == "action"
    assert body["details"]["errors"][0]["field"] == "action"


def test_a_wrong_query_type_names_the_parameter(client: TestClient) -> None:  # noqa: F811
    r = client.get("/api/v1/queries/find-items?limit=abc", headers=H)
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "validation" and body["details"]["field"] == "limit"
    assert "limit" in body["message"]
