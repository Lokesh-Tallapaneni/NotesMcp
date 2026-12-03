"""The Map reads only items with dependencies, per project, or as project clusters."""

from __future__ import annotations

from typing import Any

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
COMPACT = {"id", "title", "status", "due_at", "days_overdue", "waiting_on", "project_id"}


def _project(client: TestClient, name: str, parent: str | None = None) -> str:  # noqa: F811
    body = {"action": "create", "name": name, "parent_id": parent}
    return str(client.post("/api/v1/projects/manage", json=body, headers=H).json()["id"])


def _task(client: TestClient, title: str, project: str | None = None) -> str:  # noqa: F811
    body: dict[str, Any] = {"title": title, "is_task": True}
    if project:
        body["project_id"] = project
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _blocks(client: TestClient, blocker: str, blocked: str) -> None:  # noqa: F811
    body = {"action": "add", "blocker_id": blocker, "blocked_id": blocked}
    assert client.post("/api/v1/dependencies/manage", json=body, headers=H).status_code == 200


def _seed(client: TestClient) -> dict[str, str]:  # noqa: F811
    eng = _project(client, "Eng")
    pay = _project(client, "Payments", eng)
    ids = {
        "a": _task(client, "A", pay),
        "b": _task(client, "B", pay),
        "c": _task(client, "C", pay),
        "d": _task(client, "D"),
        "lonely": _task(client, "Lonely", pay),
        "pay": pay,
    }
    _blocks(client, ids["a"], ids["b"])
    _blocks(client, ids["b"], ids["c"])
    _blocks(client, ids["c"], ids["d"])
    return ids


def test_the_map_view_has_only_linked_items_in_compact_form(client) -> None:  # noqa: F811
    ids = _seed(client)
    data = client.get("/api/v1/graph?view=map").json()
    assert data["view"] == "map" and data["total"] == 4
    assert {n["title"] for n in data["nodes"]} == {"A", "B", "C", "D"}
    assert all(set(n) == COMPACT for n in data["nodes"])
    assert [ids["a"], ids["b"]] in data["blocks"]


def test_a_project_keeps_its_items_and_what_they_wait_on_elsewhere(client) -> None:  # noqa: F811
    ids = _seed(client)
    data = client.get(f"/api/v1/graph?project_id={ids['pay']}").json()
    # C holds up D outside the project: D comes along so the wait is not lost.
    assert {n["title"] for n in data["nodes"]} == {"A", "B", "C", "D"} and data["total"] == 3
    assert sorted(map(tuple, data["blocks"])) == sorted(
        [(ids["a"], ids["b"]), (ids["b"], ids["c"]), (ids["c"], ids["d"])]
    )
    loose = client.get("/api/v1/graph?view=map&project_id=none").json()
    assert {n["title"] for n in loose["nodes"]} == {"C", "D"} and loose["total"] == 1


def test_clusters_count_each_project_without_sending_nodes(client) -> None:  # noqa: F811
    ids = _seed(client)
    data = client.get("/api/v1/graph?clusters=1").json()
    assert data["view"] == "clusters" and data["total"] == 4 and data["threshold"] == 120
    assert "nodes" not in data
    pay = next(c for c in data["clusters"] if c["project_id"] == ids["pay"])
    assert pay["path"] == "Eng / Payments" and pay["nodes"] == 3
    assert pay["blocked"] == 2 and pay["open"] == 3
    loose = next(c for c in data["clusters"] if c["project_id"] is None)
    assert loose["name"] == "No project" and loose["nodes"] == 1 and loose["blocked"] == 1
    assert data["clusters"][0]["project_id"] == ids["pay"]  # most blocked first


def test_the_tree_graph_is_unchanged(client) -> None:  # noqa: F811
    _seed(client)
    data = client.get("/api/v1/graph").json()
    assert len(data["nodes"]) == 5 and "view" not in data
    assert {"parent_id", "source", "ref", "is_task"} <= set(data["nodes"][0])


def test_an_unknown_view_is_refused(client) -> None:  # noqa: F811
    r = client.get("/api/v1/graph?view=board")
    assert r.status_code == 422 and r.json()["details"]["field"] == "view"


def test_the_map_page_asks_for_clusters_first_and_expands_one_project() -> None:
    from pathlib import Path

    js = (
        Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "graph.js"
    ).read_text(encoding="utf-8")
    assert '"/api/v1/graph?clusters=1"' in js and "c.total > c.threshold" in js
    assert '"/api/v1/graph?view=map&project_id=" + encodeURIComponent(project)' in js
    assert '<button type="button" class="btn" data-expand="' in js  # a real button: keyboard
    assert "data-clusters" in js and "var MAX_CARDS = 120;" in js
