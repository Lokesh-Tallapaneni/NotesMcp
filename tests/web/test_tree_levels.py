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
    r = client.get(f"/api/v1/tree?{query}", headers=H)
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
    body = {"blocker_id": blocker, "blocked_id": blocked}
    client.post("/api/v1/dependencies/manage", json={"action": "add", **body}, headers=H)
    rows = {n["title"]: n for n in _tree(client, "loose=true")["items"]}
    assert rows["Blocked"]["waits_on"] == [{"id": blocker, "title": "Blocker"}]
    assert rows["Blocked"]["waits_on_count"] == 1 and rows["Blocker"]["holds_up_count"] == 1


def test_bad_parent_and_limit_are_refused(client) -> None:  # noqa: F811
    assert client.get("/api/v1/tree?parent_id=nope", headers=H).status_code == 404
    assert client.get("/api/v1/tree?limit=0", headers=H).status_code == 422
