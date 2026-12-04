"""The command palette feed: the > commands filter, the @ person filter and the Commands entries."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _feed(client: TestClient, q: str) -> list[dict]:  # noqa: F811
    return client.get("/api/v1/palette", params={"q": q}, headers=H).json()["items"]


def test_the_greater_than_prefix_lists_only_commands(client: TestClient) -> None:  # noqa: F811
    items = _feed(client, ">")
    assert items and {i["kind"] for i in items} == {"command"}
    assert {i["action"] for i in items} >= {"new-item", "sync-all", "shortcuts", "create-key"}


def test_text_after_the_prefix_narrows_the_commands(client: TestClient) -> None:  # noqa: F811
    assert [i["action"] for i in _feed(client, ">sync")] == ["sync-all"]
    assert _feed(client, ">zzzz") == []


def test_commands_also_show_up_in_ordinary_results(client: TestClient) -> None:  # noqa: F811
    items = _feed(client, "")
    assert any(i["kind"] == "command" and i["action"] == "new-item" for i in items)
    assert any(i["kind"] == "scope" for i in items)


def test_commands_do_not_crowd_out_a_specific_search(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "Quarterly report", "is_task": True}, headers=H)
    kinds = [i["kind"] for i in _feed(client, "quarterly")]
    assert "item" in kinds and "command" not in kinds


def test_the_at_prefix_offers_an_assignee_search(client: TestClient) -> None:  # noqa: F811
    [only] = _feed(client, "@priya")
    assert only["kind"] == "person" and only["label"] == "Assigned to priya"
    assert only["href"] == "/search?q=assignee%3Apriya"


def test_a_bare_at_sign_offers_nothing(client: TestClient) -> None:  # noqa: F811
    assert _feed(client, "@") == [] and _feed(client, "@   ") == []


def test_the_hash_prefix_still_finds_tags(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "x", "tags": ["payments"]}, headers=H)
    labels = [i["label"] for i in _feed(client, "#pay")]
    assert "#payments" in labels


def test_a_project_entry_carries_the_projects_id(client: TestClient) -> None:  # noqa: F811
    made = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Payments revamp"}, headers=H
    )
    project = made.json()["id"]
    for query in ("pay", "project:pay"):
        entries = client.get("/api/v1/palette", params={"q": query}, headers=H).json()["items"]
        projects = [e for e in entries if e["kind"] == "project"]
        assert projects and projects[0]["id"] == project


def test_other_entries_are_unchanged_by_the_project_id(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "Pay the invoice", "is_task": True}, headers=H)
    entries = client.get("/api/v1/palette", params={"q": "invoice"}, headers=H).json()["items"]
    assert any(e["kind"] in {"item", "note"} and e.get("id") for e in entries)
