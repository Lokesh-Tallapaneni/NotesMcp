"""GET /api/v1/projects/{id}/view: one project's counts, blockers, next due items and notes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _project(client: TestClient, name: str = "Checkout") -> str:  # noqa: F811
    return str(
        client.post(
            "/api/v1/projects/manage", json={"action": "create", "name": name}, headers=H
        ).json()["id"]
    )


def _item(
    client: TestClient,  # noqa: F811
    title: str,
    project: str,
    *,
    task: bool = True,
    days: int | None = None,
) -> str:
    made = client.post(
        "/api/v1/items", json={"title": title, "is_task": task, "project_id": project}, headers=H
    ).json()["id"]
    if days is not None:
        due = (datetime.now(UTC) + timedelta(days=days)).isoformat()
        client.patch(f"/api/v1/items/{made}", json={"due": due}, headers=H)
    return str(made)


def _view(client: TestClient, project: str) -> dict:  # noqa: F811
    return client.get(f"/api/v1/projects/{project}/view", headers=H).json()


def test_counts_cover_done_overdue_and_waiting(client: TestClient) -> None:  # noqa: F811
    proj = _project(client)
    late = _item(client, "Late", proj, days=-3)
    blocker = _item(client, "Blocker", proj, days=5)
    blocked = _item(client, "Blocked", proj)
    finished = _item(client, "Finished", proj)
    client.patch(f"/api/v1/items/{finished}", json={"done": True}, headers=H)
    client.post(
        "/api/v1/dependencies/manage",
        json={"action": "add", "blocker_id": blocker, "blocked_id": blocked},
        headers=H,
    )
    data = _view(client, proj)
    assert data["project"]["name"] == "Checkout"
    assert data["counts"] == {"done": 1, "total": 4, "overdue": 1, "waiting": 1}
    assert {t["id"] for t in data["tasks"]} == {late, blocker, blocked}


def test_blocking_lists_the_task_holding_up_most_and_next_due_is_date_ordered(
    client: TestClient,  # noqa: F811
) -> None:
    proj = _project(client)
    big = _item(client, "Big blocker", proj, days=9)
    small = _item(client, "Small blocker", proj, days=2)
    waiting = [_item(client, f"Waits {i}", proj) for i in range(3)]
    for w in waiting:
        client.post(
            "/api/v1/dependencies/manage",
            json={"action": "add", "blocker_id": big, "blocked_id": w},
            headers=H,
        )
    client.post(
        "/api/v1/dependencies/manage",
        json={"action": "add", "blocker_id": small, "blocked_id": waiting[0]},
        headers=H,
    )
    data = _view(client, proj)
    assert [t["title"] for t in data["blocking"]] == ["Big blocker", "Small blocker"]
    assert data["blocking"][0]["holds_up"] == 3
    assert [t["title"] for t in data["next_due"]] == ["Small blocker", "Big blocker"]


def test_notes_are_listed_and_other_projects_are_left_out(client: TestClient) -> None:  # noqa: F811
    proj, other = _project(client), _project(client, "Other")
    _item(client, "Design review", proj, task=False)
    _item(client, "Elsewhere", other)
    data = _view(client, proj)
    assert [n["title"] for n in data["notes"]] == ["Design review"]
    assert data["counts"]["total"] == 0 and data["tasks"] == []


def test_an_empty_project_has_zero_counts(client: TestClient) -> None:  # noqa: F811
    data = _view(client, _project(client))
    assert data["counts"] == {"done": 0, "total": 0, "overdue": 0, "waiting": 0}
    assert data["blocking"] == [] and data["next_due"] == []


def test_an_unknown_project_is_404(client: TestClient) -> None:  # noqa: F811
    r = client.get("/api/v1/project-view/01NOSUCHPROJECT0000000000", headers=H)
    assert r.status_code == 404


def test_the_page_renders_for_any_id_and_shows_the_error_client_side(
    client: TestClient,  # noqa: F811
) -> None:
    assert client.get("/projects/01NOSUCHPROJECT0000000000").status_code == 200
