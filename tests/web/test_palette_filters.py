"""The command palette feed: the > commands filter, the @ person filter and the Commands entries."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _feed(client: TestClient, q: str) -> list[dict]:  # noqa: F811
    return client.get("/api/ui/palette", params={"q": q}, headers=H).json()["items"]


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
    assert not any(i["kind"] == "scope" for i in items)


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
    made = client.post("/api/v1/projects", json={"name": "Payments revamp"}, headers=H)
    project = made.json()["id"]
    for query in ("pay", "project:pay"):
        entries = client.get("/api/ui/palette", params={"q": query}, headers=H).json()["items"]
        projects = [e for e in entries if e["kind"] == "project"]
        assert projects and projects[0]["id"] == project


def test_other_entries_are_unchanged_by_the_project_id(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "Pay the invoice", "is_task": True}, headers=H)
    entries = client.get("/api/ui/palette", params={"q": "invoice"}, headers=H).json()["items"]
    assert any(e["kind"] in {"item", "note"} and e.get("id") for e in entries)


def test_sibling_projects_with_one_name_stay_two_entries(client: TestClient) -> None:  # noqa: F811
    def create(name: str, parent: str | None = None) -> str:
        body = {"name": name, **({"parent_id": parent} if parent else {})}
        made = client.post("/api/v1/projects", json=body, headers=H)
        assert made.status_code == 201, made.text
        return str(made.json()["id"])

    data, web = create("Data"), create("Web")
    api_data, api_web = create("API", data), create("API", web)
    for query in ("api", "project:api"):
        entries = client.get("/api/ui/palette", params={"q": query}, headers=H).json()["items"]
        found = {e["id"]: e for e in entries if e["kind"] == "project"}
        assert found[api_data]["label"] == "Data › API"  # noqa: RUF001
        assert found[api_web]["label"] == "Web › API"  # noqa: RUF001
        assert found[api_data]["href"] == f"/projects/{api_data}"


def test_see_all_results_stays_when_the_feed_is_full(client: TestClient) -> None:  # noqa: F811
    for n in range(20):
        client.post("/api/v1/items", json={"title": f"api task {n}"}, headers=H)
        client.post("/api/v1/projects", json={"name": f"api project {n}"}, headers=H)
    items = _feed(client, "api")
    assert len(items) == 30
    assert items[-1]["group"] == "more" and items[-1]["label"] == "See all results for “api”"


def test_see_all_results_stays_beside_a_filter_search(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/projects", json={"name": "Platform"}, headers=H)
    items = _feed(client, "project:plat")
    assert [i.get("group") for i in items].count("more") == 1 and items[-1]["group"] == "more"


def test_a_filter_query_offers_its_search_once(client: TestClient) -> None:  # noqa: F811
    # "Search: due:today" and "See all results" opened the same page, and the first one's
    # subtitle read "scope=today".
    items = _feed(client, "due:today")
    to_search = [i for i in items if i["href"].startswith("/search?")]
    assert len(to_search) == 1, to_search
    assert to_search[0]["label"] == "Search: due:today" and to_search[0]["sub"] == "Search page"
    assert items[0] == to_search[0]
