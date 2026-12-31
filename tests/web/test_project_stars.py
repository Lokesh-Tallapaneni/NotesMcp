"""C28: a project can be starred; starred projects are the sidebar's (and the phone Menu's) list."""

from __future__ import annotations

from datetime import datetime, tzinfo

import pytest
from veloce import TestClient

from notesmcp.services._shared import PATH_SEPARATOR
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1"


def _project(client: TestClient, name: str, parent: str | None = None) -> str:  # noqa: F811
    body = {"name": name, "parent_id": parent}
    return str(client.post(f"{P}/projects", json=body, headers=H).json()["id"])


def _star(client: TestClient, pid: str, on: bool) -> dict[str, object]:  # noqa: F811
    r = client.put(f"{P}/projects/{pid}/star", json={"starred": on}, headers=H)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _nav(client: TestClient) -> list[tuple[str, bool]]:  # noqa: F811
    projects = client.get("/api/ui/nav/counts", headers=H).json()["projects"]
    return [(p["name"], p["starred"]) for p in projects]


def test_a_star_is_answered_and_leaves_the_project_unedited(
    client: TestClient,  # noqa: F811
) -> None:
    pid = _project(client, "Launch")
    before = client.get(f"{P}/projects/{pid}", headers=H).json()["updated_at"]
    assert _star(client, pid, True) == {"id": pid, "starred": True}
    assert client.get(f"{P}/projects/{pid}", headers=H).json()["updated_at"] == before
    assert _star(client, pid, False) == {"id": pid, "starred": False}


def test_starred_projects_are_the_sidebar_list_in_the_order_starred(
    client: TestClient,  # noqa: F811
) -> None:
    home, work = _project(client, "Home"), _project(client, "Work")
    _project(client, "Garden")
    _star(client, work, True)
    _star(client, home, True)
    _star(client, work, True)  # starring again keeps its place
    assert _nav(client) == [("Work", True), ("Home", True)]
    _star(client, work, False)
    assert _nav(client) == [("Home", True)]
    client.patch(f"{P}/projects/{home}", json={"archived": True}, headers=H)
    assert ("Home", True) not in _nav(client), "an archived project leaves the sidebar"


def test_with_nothing_starred_the_sidebar_keeps_the_busiest_unstarred(
    client: TestClient,  # noqa: F811
) -> None:
    pid = _project(client, "Busy")
    client.post(
        f"{P}/items", json={"title": "Do it", "is_task": True, "project_id": pid}, headers=H
    )
    assert _nav(client) == [("Busy", False)]


def test_a_starred_project_is_named_by_its_path(client: TestClient) -> None:  # noqa: F811
    api = _project(client, "API", parent=_project(client, "Data"))
    _star(client, api, True)
    assert _nav(client) == [(f"Data{PATH_SEPARATOR}API", True)]


def test_starring_an_unknown_project_is_not_found(client: TestClient) -> None:  # noqa: F811
    r = client.put(
        f"{P}/projects/01NOSUCHPROJECT0000000000/star", json={"starred": True}, headers=H
    )
    assert r.status_code == 404


def test_a_star_must_say_true_or_false(client: TestClient) -> None:  # noqa: F811
    pid = _project(client, "Launch")
    for body in ({"starred": None}, {}, {"starred": "yes"}):
        r = client.put(f"{P}/projects/{pid}/star", json=body, headers=H)
        assert r.status_code == 422, (body, r.status_code)


def test_stars_given_in_the_same_clock_tick_keep_their_order(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Stopped(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Stopped:
            return cls(2026, 1, 1, tzinfo=tz)

    monkeypatch.setattr("notesmcp.cache._project_updates.datetime", Stopped)
    names = ["Ada", "Bea", "Cid"]
    ids = [_project(client, name) for name in names]
    for pid in reversed(ids):
        _star(client, pid, True)
    assert _nav(client) == [("Cid", True), ("Bea", True), ("Ada", True)]
