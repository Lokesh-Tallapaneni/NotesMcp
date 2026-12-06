"""Local items take a free-text assignee; "assigned to me" matches my name."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _task(client: TestClient, title: str) -> str:  # noqa: F811
    return str(client.post("/api/v1/items", json={"title": title, "is_task": True}).json()["id"])


def _assign(client: TestClient, item_id: str, who: object):  # noqa: F811
    return client.patch(f"/api/v1/items/{item_id}", json={"assignee": who}, headers=H)


def _titles(client: TestClient, query: str) -> list[str]:  # noqa: F811
    return sorted(t["title"] for t in client.get(f"/api/ui/tasks/view?{query}").json()["items"])


def test_a_local_item_takes_an_assignee_and_shows_it_everywhere(client) -> None:  # noqa: F811
    tid = _task(client, "Call Sam")
    r = _assign(client, tid, "  Priya  ")
    assert r.status_code == 200, r.text
    assert r.json()["assignee"] == "Priya"
    assert client.get(f"/api/v1/items/{tid}").json()["item"]["assignee"] == "Priya"
    assert client.get(f"/api/ui/items/{tid}/view").json()["item"]["assignee"] == "Priya"
    row = next(t for t in client.get("/api/ui/tasks/view").json()["items"] if t["id"] == tid)
    assert row["assignee"] == "Priya"
    found = client.get("/api/v1/queries/find-items?is_task=true").json()["items"]
    assert next(i for i in found if i["id"] == tid)["assignee"] == "Priya"


def test_null_clears_the_assignee_and_blank_is_refused(client) -> None:  # noqa: F811
    tid = _task(client, "Call Sam")
    _assign(client, tid, "Priya")
    assert _assign(client, tid, None).json()["assignee"] is None
    _assign(client, tid, "Priya")
    for blank in ("", "   "):
        assert _assign(client, tid, blank).status_code == 422
    assert client.get(f"/api/v1/items/{tid}").json()["item"]["assignee"] == "Priya"


def test_an_assignee_may_be_called_none(client) -> None:  # noqa: F811
    tid = _task(client, "Call Sam")
    assert _assign(client, tid, "None").json()["assignee"] == "None"


def test_an_assignee_longer_than_100_characters_is_refused(client) -> None:  # noqa: F811
    r = _assign(client, _task(client, "Call Sam"), "x" * 101)
    assert r.status_code == 422 and r.json()["details"]["field"] == "assignee"


def test_the_filter_matches_part_of_a_name_in_any_case(client) -> None:  # noqa: F811
    a, b = _task(client, "A"), _task(client, "B")
    _task(client, "C")
    _assign(client, a, "Priya Patel")
    _assign(client, b, "Sam")
    assert _titles(client, "assignee=priya") == ["A"]
    page = client.get("/api/ui/tasks/view?assignee=sam").json()
    assert page["total"] == 1 and page["tab_counts"]["all"] == 1


def test_assigned_to_me_needs_my_name_for_local_items(client) -> None:  # noqa: F811
    mine, other = _task(client, "Mine"), _task(client, "Theirs")
    _assign(client, mine, "sam lee")
    _assign(client, other, "Priya")
    assert _titles(client, "assignee=me") == []
    assert client.put("/api/v1/settings/me", json={"name": "  Sam Lee "}, headers=H).json() == {
        "name": "Sam Lee"
    }
    assert _titles(client, "assignee=me") == ["Mine"]


def test_my_name_round_trips_clears_and_is_capped(client) -> None:  # noqa: F811
    assert client.get("/api/v1/settings/me").json() == {"name": ""}
    client.put("/api/v1/settings/me", json={"name": "Sam"}, headers=H)
    assert client.get("/api/v1/settings/me").json() == {"name": "Sam"}
    client.put("/api/v1/settings/me", json={"name": ""}, headers=H)
    assert client.get("/api/v1/settings/me").json() == {"name": ""}
    r = client.put("/api/v1/settings/me", json={"name": "n" * 101}, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == "name"


def test_recent_assignees_are_distinct_newest_first(client) -> None:  # noqa: F811
    for title, who in [("A", "Priya"), ("B", "Sam"), ("C", "priya")]:
        _assign(client, _task(client, title), who)
    names = client.get("/api/v1/queries/assignees").json()["assignees"]
    assert [n.lower() for n in names] == ["priya", "sam"]
