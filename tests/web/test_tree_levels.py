"""GET /tree reads the hierarchy one level at a time, with roll-ups on each row."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _item(client: TestClient, title: str, parent: str | None = None, **extra: Any) -> str:  # noqa: F811
    body = {"title": title, "is_task": True, **extra}
    item_id = str(client.post("/api/v1/items", json=body, headers=H).json()["id"])
    if parent:
        r = client.patch(f"/api/v1/items/{item_id}", json={"parent_id": parent}, headers=H)
        assert r.status_code == 200, r.text
    return item_id


def _tree(client: TestClient, query: str = "") -> dict[str, Any]:  # noqa: F811
    r = client.get(f"/api/ui/tree?{query}", headers=H)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _seed(client: TestClient) -> dict[str, str]:  # noqa: F811
    epic = _item(client, "Epic")
    story = _item(client, "Story", epic)
    done = _item(client, "Done task", story)
    client.patch(f"/api/v1/items/{done}", json={"done": True}, headers=H)
    late = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    _item(client, "Late task", story, due=late)
    _item(client, "Quiet epic")
    _item(client, "Alpha loose")
    _item(client, "Beta loose")
    return {"epic": epic, "story": story}


def test_the_top_level_lists_branches_and_counts_the_loose_items(client) -> None:  # noqa: F811
    _seed(client)
    top = _tree(client)
    assert [n["title"] for n in top["items"]] == ["Epic"]
    epic = top["items"][0]
    assert epic["children"] == 1 and epic["total_below"] == 3 and epic["done_below"] == 1
    assert top["loose_total"] == 3 and top["total"] == 1 and top["next_cursor"] is None
    loose = _tree(client, "loose=true")
    assert [n["title"] for n in loose["items"]] == ["Alpha loose", "Beta loose", "Quiet epic"]
    assert loose["loose_total"] is None


def test_children_load_on_demand_a_page_at_a_time(client) -> None:  # noqa: F811
    ids = _seed(client)
    first = _tree(client, f"parent_id={ids['story']}&limit=1")
    assert [n["title"] for n in first["items"]] == ["Done task"]
    assert first["total"] == 2 and first["next_cursor"]
    rest = _tree(client, f"parent_id={ids['story']}&limit=1&cursor={first['next_cursor']}")
    assert [n["title"] for n in rest["items"]] == ["Late task"] and rest["next_cursor"] is None
    assert rest["items"][0]["status"] == "overdue"


def test_attention_keeps_only_paths_to_overdue_or_waiting_work(client) -> None:  # noqa: F811
    ids = _seed(client)
    assert [n["title"] for n in _tree(client, "attention=true")["items"]] == ["Epic"]
    assert _tree(client, "attention=true&loose=true")["items"] == []
    kids = _tree(client, f"parent_id={ids['story']}&attention=true")["items"]
    assert [n["title"] for n in kids] == ["Late task"]


def test_rows_name_what_they_wait_on_and_hold_up(client) -> None:  # noqa: F811
    blocker = _item(client, "Blocker")
    blocked = _item(client, "Blocked")
    body = {"from_item_id": blocker, "to_item_id": blocked, "link_type": "blocks"}
    client.post("/api/v1/links", json={**body}, headers=H)
    rows = {n["title"]: n for n in _tree(client, "loose=true")["items"]}
    assert rows["Blocked"]["waits_on"] == [{"id": blocker, "title": "Blocker"}]
    assert rows["Blocked"]["waits_on_count"] == 1 and rows["Blocker"]["holds_up_count"] == 1


def test_bad_parent_and_limit_are_refused(client) -> None:  # noqa: F811
    assert client.get("/api/ui/tree?parent_id=nope", headers=H).status_code == 404
    assert client.get("/api/ui/tree?limit=0", headers=H).status_code == 422


def test_a_project_id_keeps_one_projects_tree(client) -> None:  # noqa: F811
    proj = client.post("/api/v1/projects", json={"name": "Billing"}, headers=H).json()["id"]
    other = client.post("/api/v1/projects", json={"name": "Docs"}, headers=H).json()["id"]
    epic = _item(client, "Billing epic", project_id=proj)
    _item(client, "Invoice step", epic, project_id=proj)
    outside = _item(client, "Docs epic", project_id=other)
    # A child in the project whose parent is not becomes a top-level row of the project's tree.
    _item(client, "Billing child of docs", outside, project_id=proj)
    _item(client, "Billing loose", project_id=proj)
    top = _tree(client, f"project_id={proj}")
    assert [n["title"] for n in top["items"]] == ["Billing epic"]
    assert top["items"][0]["total_below"] == 1 and top["loose_total"] == 2
    loose = _tree(client, f"project_id={proj}&loose=true")
    assert [n["title"] for n in loose["items"]] == ["Billing child of docs", "Billing loose"]
    # Its only child is in Billing, so in Docs' own tree the epic stands alone.
    assert _tree(client, f"project_id={other}")["loose_total"] == 1
    assert _tree(client, "project_id=01NOPE")["items"] == []


def test_a_page_cursor_belongs_to_its_project(client) -> None:  # noqa: F811
    proj = client.post("/api/v1/projects", json={"name": "Billing"}, headers=H).json()["id"]
    for n in range(3):
        _item(client, f"Loose {n}", project_id=proj)
    first = _tree(client, f"project_id={proj}&loose=true&limit=1")
    cursor = first["next_cursor"]
    assert cursor
    # The cursor works in its own project, so the refusal below is about scope, not a bad cursor.
    second = _tree(client, f"project_id={proj}&loose=true&limit=1&cursor={cursor}")
    assert [n["title"] for n in second["items"]] != [n["title"] for n in first["items"]]
    assert len(second["items"]) == 1
    r = client.get(f"/api/ui/tree?loose=true&limit=1&cursor={cursor}", headers=H)
    assert r.status_code == 422, r.text


def test_none_keeps_the_items_without_a_project(client) -> None:  # noqa: F811
    proj = client.post("/api/v1/projects", json={"name": "Billing"}, headers=H).json()["id"]
    _item(client, "In billing", project_id=proj)
    _item(client, "Nowhere")
    loose = _tree(client, "project_id=none&loose=true")
    assert [n["title"] for n in loose["items"]] == ["Nowhere"]


def test_a_search_keeps_each_match_with_its_parents_and_children(client) -> None:  # noqa: F811
    ids = _seed(client)
    _item(client, "Late follow-up", ids["story"])
    top = _tree(client, "q=late")
    assert [n["title"] for n in top["items"]] == ["Epic"]
    assert top["items"][0]["match_below"] is True and top["loose_total"] == 0
    story = _tree(client, f"q=late&parent_id={ids['epic']}")["items"]
    assert [(n["title"], n["match_below"]) for n in story] == [("Story", True)]
    found = _tree(client, f"q=late&parent_id={ids['story']}")["items"]
    assert [(n["title"], n["match_below"]) for n in found] == [
        ("Late follow-up", False),
        ("Late task", False),
    ]
    # A matching parent keeps everything under it, so its children show without matching.
    under = _tree(client, f"q=story&parent_id={ids['story']}")["items"]
    assert [n["title"] for n in under] == ["Done task", "Late follow-up", "Late task"]


def test_a_search_reads_a_title_as_it_shows_and_finds_loose_items(client) -> None:  # noqa: F811
    _seed(client)
    _item(client, "Read [the spec](https://example.com/spec) first")
    top = _tree(client, "q=the+spec")
    assert top["items"] == [] and top["loose_total"] == 1
    loose = _tree(client, "q=the+spec&loose=true")["items"]
    assert [n["title"] for n in loose] == ["Read [the spec](https://example.com/spec) first"]
    assert _tree(client, "q=example.com")["loose_total"] == 0


def test_a_search_cursor_belongs_to_its_search(client) -> None:  # noqa: F811
    for n in range(3):
        _item(client, f"Loose {n}")
    first = _tree(client, "loose=true&q=loose&limit=2")
    assert first["next_cursor"]
    r = client.get(f"/api/ui/tree?loose=true&q=other&cursor={first['next_cursor']}", headers=H)
    assert r.status_code == 422
