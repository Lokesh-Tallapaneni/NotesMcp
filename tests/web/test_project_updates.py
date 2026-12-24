"""Project targets, status updates and the health they drive on the project view."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _project(client: TestClient) -> str:  # noqa: F811
    return str(client.post("/api/v1/projects", json={"name": "Revamp"}, headers=H).json()["id"])


def _view(client: TestClient, project: str) -> dict:  # noqa: F811
    return client.get(f"/api/ui/projects/{project}/view", headers=H).json()


def test_a_new_project_has_no_target_updates_or_reported_health(client: TestClient) -> None:  # noqa: F811
    view = _view(client, _project(client))
    assert view["target_at"] is None and view["days_to_target"] is None
    assert (
        view["updates"] == [] and view["health"] == "on_track" and view["health_reported"] is False
    )


def test_posting_an_update_lists_it_newest_first_and_sets_reported_health(
    client: TestClient,  # noqa: F811
) -> None:
    proj = _project(client)
    client.post(f"/api/v1/projects/{proj}/updates", json={"body": "Kickoff done"}, headers=H)
    client.post(
        f"/api/v1/projects/{proj}/updates",
        json={"body": "Contract slipped", "health": "off_track"},
        headers=H,
    )
    view = _view(client, proj)
    assert [u["body"] for u in view["updates"]] == ["Contract slipped", "Kickoff done"]
    assert view["health"] == "off_track" and view["health_reported"] is True
    listed = client.get(f"/api/v1/projects/{proj}/updates", headers=H).json()["items"]
    assert len(listed) == 2


def test_health_falls_back_to_overdue_work_when_no_update_reports_one(
    client: TestClient,  # noqa: F811
) -> None:
    proj = _project(client)
    made = client.post(
        "/api/v1/items", json={"title": "Late", "is_task": True, "project_id": proj}, headers=H
    ).json()["id"]
    client.patch(
        f"/api/v1/items/{made}",
        json={"due": (datetime.now(UTC) - timedelta(days=2)).isoformat()},
        headers=H,
    )
    assert _view(client, proj)["health"] == "off_track"


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"body": "   "}, "body"),
        ({"body": "x" * 2001}, "body"),
        ({"body": "ok", "health": "great"}, "health"),
    ],
)
def test_invalid_updates_are_rejected_and_not_stored(
    client: TestClient,  # noqa: F811
    payload: dict,
    field: str,
) -> None:
    proj = _project(client)
    r = client.post(f"/api/v1/projects/{proj}/updates", json=payload, headers=H)
    assert r.status_code in {400, 422} and field in r.text
    assert _view(client, proj)["updates"] == []


def test_updates_on_an_unknown_project_are_404(client: TestClient) -> None:  # noqa: F811
    missing = "01NOSUCHPROJECT0000000000"
    assert (
        client.post(
            f"/api/v1/projects/{missing}/updates", json={"body": "hi"}, headers=H
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/projects/{missing}/updates", headers=H).status_code == 404
    assert (
        client.patch(
            f"/api/v1/projects/{missing}", json={"target": "2030-01-01"}, headers=H
        ).status_code
        == 404
    )


def test_a_target_reports_days_remaining_and_can_be_cleared(client: TestClient) -> None:  # noqa: F811
    proj = _project(client)
    day = (datetime.now(UTC) + timedelta(days=17)).date().isoformat()
    assert (
        client.patch(f"/api/v1/projects/{proj}", json={"target": day}, headers=H).status_code == 200
    )
    assert _view(client, proj)["days_to_target"] == 17
    client.patch(f"/api/v1/projects/{proj}", json={"target": None}, headers=H)
    assert _view(client, proj)["target_at"] is None


def test_an_unreadable_target_is_rejected(client: TestClient) -> None:  # noqa: F811
    proj = _project(client)
    r = client.patch(f"/api/v1/projects/{proj}", json={"target": "whenever it is done"}, headers=H)
    assert r.status_code in {400, 422} and _view(client, proj)["target_at"] is None


def test_a_read_only_key_cannot_post_updates_or_set_targets(client: TestClient) -> None:  # noqa: F811
    proj = _project(client)
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    reader = {**H, "Authorization": f"Bearer {token}"}
    assert (
        client.post(
            f"/api/v1/projects/{proj}/updates", json={"body": "hi"}, headers=reader
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/projects/{proj}", json={"target": "2030-01-01"}, headers=reader
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/projects/{proj}/updates", headers=reader).status_code == 200


def test_the_burnup_counts_scope_and_done_per_week(client: TestClient) -> None:  # noqa: F811
    proj = _project(client)
    a = client.post(
        "/api/v1/items", json={"title": "A", "is_task": True, "project_id": proj}, headers=H
    ).json()["id"]
    client.post(
        "/api/v1/items", json={"title": "B", "is_task": True, "project_id": proj}, headers=H
    )
    client.patch(f"/api/v1/items/{a}", json={"done": True}, headers=H)
    burn = _view(client, proj)["burnup"]
    assert len(burn) == 4
    assert burn[-1]["scope"] == 2 and burn[-1]["done"] == 1
    assert burn[0]["scope"] == 0


def test_updates_page_with_a_cursor_and_refuse_a_forged_one(client: TestClient) -> None:  # noqa: F811
    proj = _project(client)
    for n in range(3):
        client.post(f"/api/v1/projects/{proj}/updates", json={"body": f"Week {n}"}, headers=H)
    first = client.get(f"/api/v1/projects/{proj}/updates?limit=2", headers=H).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    rest = client.get(
        f"/api/v1/projects/{proj}/updates?limit=2&cursor={first['next_cursor']}", headers=H
    ).json()
    seen = [u["body"] for u in first["items"] + rest["items"]]
    assert sorted(seen) == ["Week 0", "Week 1", "Week 2"] and rest["next_cursor"] is None
    bad = client.get(f"/api/v1/projects/{proj}/updates?cursor=nonsense", headers=H)
    assert bad.status_code == 422 and bad.json()["details"]["field"] == "cursor"
