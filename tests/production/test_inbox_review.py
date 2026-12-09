"""Inbox review queue: agent changes are diffed, and can be accepted or reverted."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

HEADERS = {"X-Requested-With": "NotesMCP"}


def _agent(
    client: TestClient,  # noqa: F811
    label: str = "claude-laptop",
    scope: str = "write",
) -> dict[str, str]:
    token = asyncio.run(ak.mint(client.app.state.service.cache, label=label, scope=scope)).token
    return {**HEADERS, "Authorization": f"Bearer {token}"}


def _as_local(client: TestClient, path: str, **kw):  # noqa: F811
    return client.post(path, headers=HEADERS, **kw)


def _changes(client: TestClient) -> list[dict]:  # noqa: F811
    return client.get("/api/v1/inbox/changes").json()["items"]


def _make(client: TestClient, title: str = "Plan", **body) -> str:  # noqa: F811
    r = client.post(
        "/api/v1/items", json={"title": title, "is_task": True, **body}, headers=HEADERS
    )
    return str(r.json()["id"])


def _item(client: TestClient, item_id: str) -> dict:  # noqa: F811
    return client.get(f"/api/v1/items/{item_id}", headers=HEADERS).json()["item"]


def test_dashboard_edits_are_not_queued_but_agent_edits_are(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "mine"}, headers=HEADERS)
    assert _changes(client) == []
    agent = _agent(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "agent edit"}, headers=agent)
    (change,) = _changes(client)
    assert change["actor"] == "claude-laptop" and change["op"] == "update_item"
    assert change["diff"] == {"title": ["mine", "agent edit"]}
    assert client.get("/api/ui/nav/counts").json()["review"] == 1


def test_revert_restores_title_and_body(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Original", body="first")
    agent = _agent(client)
    client.patch(
        f"/api/v1/items/{item}", json={"title": "Changed", "body": "second"}, headers=agent
    )
    (change,) = _changes(client)
    assert _as_local(client, f"/api/v1/inbox/changes/{change['id']}/revert").status_code == 200
    now = _item(client, item)
    assert (now["title"], now["body"]) == ("Original", "first")
    assert _changes(client) == []


def test_revert_restores_due_date_done_state_and_tags(client: TestClient) -> None:  # noqa: F811
    due = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    item = _make(client, "Task")
    client.patch(f"/api/v1/items/{item}", json={"due": due}, headers=HEADERS)
    agent = _agent(client)
    client.patch(f"/api/v1/items/{item}", json={"due": None}, headers=agent)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=agent)
    client.patch(f"/api/v1/items/{item}", json={"add_tags": ["x"]}, headers=agent)
    changes = {c["op"]: c for c in _changes(client)}
    for op in ("add_tags", "mark_done", "update_item", "set_due"):
        if op in changes:
            assert (
                _as_local(client, f"/api/v1/inbox/changes/{changes[op]['id']}/revert").status_code
                == 200
            )
    now = _item(client, item)
    assert now["done"] is False and now["tag_ids"] == []
    assert now["due_at"] and now["due_at"][:10] == due[:10]


def test_revert_of_archive_and_project_move(client: TestClient) -> None:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "P"}, headers=HEADERS).json()["id"]
    item = _make(client, "Task")
    agent = _agent(client)
    client.patch(f"/api/v1/items/{item}", json={"project_id": project}, headers=agent)
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=agent)
    for change in _changes(client):
        assert _as_local(client, f"/api/v1/inbox/changes/{change['id']}/revert").status_code == 200
    now = _item(client, item)
    assert now["archived"] is False and now["project_id"] is None


def test_revert_of_a_created_item_archives_it(client: TestClient) -> None:  # noqa: F811
    agent = _agent(client)
    made = client.post("/api/v1/items", json={"title": "agent note"}, headers=agent).json()["id"]
    (change,) = _changes(client)
    assert "__created__" in change["diff"]
    _as_local(client, f"/api/v1/inbox/changes/{change['id']}/revert")
    everything = client.get(
        "/api/v1/queries/find-items?include_archived=true", headers=HEADERS
    ).json()["items"]
    assert [i["archived"] for i in everything if i["id"] == made] == [True]


def test_accept_keeps_the_change_and_clears_the_queue(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "kept"}, headers=_agent(client))
    (change,) = _changes(client)
    answer = _as_local(client, f"/api/v1/inbox/changes/{change['id']}/accept")
    assert answer.status_code == 200
    assert answer.json() == {"id": change["id"], "item_id": item, "review_state": "accepted"}
    assert _changes(client) == [] and _item(client, item)["title"] == "kept"


def test_revert_answers_the_reverted_change(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "undone"}, headers=_agent(client))
    (change,) = _changes(client)
    answer = _as_local(client, f"/api/v1/inbox/changes/{change['id']}/revert").json()
    assert answer == {"id": change["id"], "item_id": item, "review_state": "reverted"}


def test_a_change_can_only_be_reviewed_once(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "x"}, headers=_agent(client))
    (change,) = _changes(client)
    _as_local(client, f"/api/v1/inbox/changes/{change['id']}/accept")
    assert _as_local(client, f"/api/v1/inbox/changes/{change['id']}/revert").status_code == 409
    assert _as_local(client, f"/api/v1/inbox/changes/{change['id']}/accept").status_code == 409


def test_revert_is_refused_when_the_item_changed_again(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Original")
    client.patch(f"/api/v1/items/{item}", json={"title": "agent"}, headers=_agent(client))
    (change,) = _changes(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "person edit"}, headers=HEADERS)
    r = _as_local(client, f"/api/v1/inbox/changes/{change['id']}/revert")
    assert r.status_code == 409 and "changed since" in r.text
    assert _item(client, item)["title"] == "person edit"


def test_unknown_change_is_404(client: TestClient) -> None:  # noqa: F811
    assert _as_local(client, "/api/v1/inbox/changes/99999/accept").status_code == 404
    assert _as_local(client, "/api/v1/inbox/changes/99999/revert").status_code == 404


def test_accept_all_clears_every_pending_change(client: TestClient) -> None:  # noqa: F811
    agent = _agent(client)
    for n in range(3):
        client.post("/api/v1/items", json={"title": f"n{n}"}, headers=agent)
    assert len(_changes(client)) == 3
    assert _as_local(client, "/api/v1/inbox/changes/accept-all").json() == {"accepted": 3}
    assert _changes(client) == []


@pytest.mark.parametrize("op_path", ["{id}/accept", "{id}/revert", "accept-all"])
def test_a_read_only_key_cannot_review(client: TestClient, op_path: str) -> None:  # noqa: F811
    item = _make(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "x"}, headers=_agent(client))
    (change,) = _changes(client)
    reader = _agent(client, "viewer", scope="read")
    path = "/api/v1/inbox/changes/" + op_path.format(id=change["id"])
    r = client.post(path, json={}, headers=reader)
    assert r.status_code == 403 and r.json()["code"] == "insufficient_scope"
    assert [c["id"] for c in _changes(client)] == [change["id"]]
    assert _item(client, item)["title"] == "x"


@pytest.mark.parametrize("scope", ["write", "admin"])
@pytest.mark.parametrize("op_path", ["accept", "revert"])
def test_an_agent_cannot_review_its_own_change(
    client: TestClient,  # noqa: F811
    op_path: str,
    scope: str,
) -> None:
    item = _make(client, "Original")
    agent = _agent(client, scope=scope)
    client.patch(f"/api/v1/items/{item}", json={"title": "agent edit"}, headers=agent)
    (change,) = _changes(client)
    r = client.post(f"/api/v1/inbox/changes/{change['id']}/{op_path}", json={}, headers=agent)
    assert r.status_code == 403
    assert r.json()["code"] == "review_not_allowed"
    assert "can't review its own changes" in r.json()["message"]
    assert [c["id"] for c in _changes(client)] == [change["id"]]
    assert _item(client, item)["title"] == "agent edit"


@pytest.mark.parametrize("op_path", ["accept", "revert"])
def test_another_write_agent_cannot_review_an_agents_change(
    client: TestClient,  # noqa: F811
    op_path: str,
) -> None:
    item = _make(client, "Original")
    client.patch(f"/api/v1/items/{item}", json={"title": "agent edit"}, headers=_agent(client))
    (change,) = _changes(client)
    other = _agent(client, "other-agent")
    r = client.post(f"/api/v1/inbox/changes/{change['id']}/{op_path}", json={}, headers=other)
    assert r.status_code == 403 and r.json()["code"] == "review_not_allowed"
    assert [c["id"] for c in _changes(client)] == [change["id"]]


def test_an_admin_key_that_is_not_the_author_can_review(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Original")
    client.patch(f"/api/v1/items/{item}", json={"title": "agent edit"}, headers=_agent(client))
    (change,) = _changes(client)
    admin = _agent(client, "owner-admin", scope="admin")
    r = client.post(f"/api/v1/inbox/changes/{change['id']}/revert", json={}, headers=admin)
    assert r.status_code == 200
    assert _item(client, item)["title"] == "Original"


def test_any_write_key_can_still_accept_a_dashboard_change(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Original")
    client.patch(f"/api/v1/items/{item}", json={"title": "mine"}, headers=HEADERS)
    mine = next(
        e for e in client.get("/api/v1/activity/feed").json()["items"] if e["op"] == "update_item"
    )
    r = client.post(f"/api/v1/inbox/changes/{mine['id']}/accept", json={}, headers=_agent(client))
    assert r.status_code == 200


@pytest.mark.parametrize("scope", ["write", "admin"])
def test_accept_all_is_refused_for_agent_keys(client: TestClient, scope: str) -> None:  # noqa: F811
    agent = _agent(client, scope=scope)
    other = _agent(client, "other-agent")
    client.post("/api/v1/items", json={"title": "mine"}, headers=agent)
    client.post("/api/v1/items", json={"title": "theirs"}, headers=other)
    r = client.post("/api/v1/inbox/changes/accept-all", json={}, headers=agent)
    assert r.status_code == 403 and r.json()["code"] == "review_not_allowed"
    assert len(_changes(client)) == 2


def test_connected_keys_report_changes_toolset_and_pending_reviews(client: TestClient) -> None:  # noqa: F811
    agent = _agent(client, "claude-laptop")
    quiet = _agent(client, "idle-phone")
    assert quiet  # minted, never used
    for n in range(2):
        client.post("/api/v1/items", json={"title": f"n{n}"}, headers=agent)
    data = client.get("/api/v1/agents/connected-keys").json()
    by_label = {k["label"]: k for k in data["items"]}
    assert by_label["claude-laptop"]["changes_today"] == 2
    assert by_label["claude-laptop"]["changes_week"] == 2
    assert by_label["idle-phone"]["changes_today"] == 0
    assert data["changes_week"] == 2 and data["pending_review"] == 2
    assert data["toolset"] in {"full", "core", "search"}


def test_activity_feed_lists_people_and_agents_with_diffs(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Plan")
    client.patch(f"/api/v1/items/{item}", json={"title": "Plan B"}, headers=_agent(client))
    feed = client.get("/api/v1/activity/feed").json()
    assert feed["next_cursor"] is None
    assert "has_more" not in feed and "truncated" not in feed
    by_op = {(e["op"], e["is_agent"]): e for e in feed["items"]}
    assert ("add_item", False) in by_op and ("update_item", True) in by_op
    agent_edit = by_op[("update_item", True)]
    assert agent_edit["diff"] == {"title": ["Plan", "Plan B"]}
    assert agent_edit["revertable"] is True and agent_edit["review"] is None
    assert by_op[("add_item", False)]["revertable"] is False


def test_activity_feed_pages_and_validates_bounds(client: TestClient) -> None:  # noqa: F811
    for n in range(5):
        _make(client, f"n{n}")
    first = client.get("/api/v1/activity/feed?limit=3").json()
    assert len(first["items"]) == 3 and first["next_cursor"] is not None
    rest = client.get(f"/api/v1/activity/feed?limit=3&cursor={first['next_cursor']}").json()
    assert len(rest["items"]) == 2 and rest["next_cursor"] is None
    assert not {e["id"] for e in first["items"]} & {e["id"] for e in rest["items"]}
    clamped = client.get("/api/v1/activity/feed?limit=9999&days=1").json()
    assert len(clamped["items"]) == 5 and clamped["limit"] < 9999
    assert client.get("/api/v1/activity/feed?days=0").status_code == 422
    assert client.get("/api/v1/activity/feed?cursor=junk").status_code == 422


def test_activity_pages_neither_repeat_nor_skip_when_changes_arrive_between_them(
    client: TestClient,  # noqa: F811
) -> None:
    """CACHE-015: with offset paging, every change made between two pages pushed a seen row onto
    the next page; the cursor starts after the last row read, so each row shows once."""
    for n in range(6):
        _make(client, f"before {n}")
    first = client.get("/api/v1/activity/feed?limit=3").json()
    for n in range(4):
        _make(client, f"between {n}")
    seen = [e["id"] for e in first["items"]]
    cursor = first["next_cursor"]
    while cursor:
        page = client.get("/api/v1/activity/feed", params={"limit": 3, "cursor": cursor}).json()
        seen += [e["id"] for e in page["items"]]
        cursor = page["next_cursor"]
    assert len(seen) == len(set(seen)) == 6
    assert seen == sorted(seen, reverse=True)


def test_activity_feed_marks_reviewed_changes(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Plan")
    client.patch(f"/api/v1/items/{item}", json={"title": "x"}, headers=_agent(client))
    events = client.get("/api/v1/activity/feed").json()["items"]
    change = next(e for e in events if e["is_agent"])
    _as_local(client, f"/api/v1/inbox/changes/{change['id']}/revert")
    events = client.get("/api/v1/activity/feed").json()["items"]
    after = [next(e for e in events if e["id"] == change["id"])]
    assert after[0]["review"] == "reverted" and after[0]["revertable"] is False
