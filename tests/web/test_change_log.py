"""One change log: activity, the review queue and an item's history are filters of /changes."""

from __future__ import annotations

import asyncio
from typing import Any

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1"


def _agent(client: TestClient) -> dict[str, str]:  # noqa: F811
    cache = client.app.state.service.cache
    token = asyncio.run(ak.mint(cache, label="bot", scope="write", kind="agent")).token
    return {**H, "Authorization": f"Bearer {token}"}


def _changes(client: TestClient, **params: Any) -> dict[str, Any]:  # noqa: F811
    response = client.get(f"{P}/changes", params=params, headers=H)
    assert response.status_code == 200, response.text
    return dict(response.json())


def _two_items_one_agent_edit(client: TestClient) -> tuple[str, str]:  # noqa: F811
    mine = client.post(f"{P}/items", json={"title": "Mine", "is_task": True}, headers=H).json()
    theirs = client.post(f"{P}/items", json={"title": "Theirs"}, headers=H).json()
    client.patch(f"{P}/items/{mine['id']}", json={"title": "Mine, renamed"}, headers=_agent(client))
    return str(mine["id"]), str(theirs["id"])


def test_every_filter_answers_the_same_row_shape(client: TestClient) -> None:  # noqa: F811
    mine, _theirs = _two_items_one_agent_edit(client)
    shapes = {
        frozenset(row)
        for answer in (
            _changes(client),
            _changes(client, review="pending"),
            _changes(client, item_id=mine),
            _changes(client, days=7),
        )
        for row in answer["items"]
    }
    assert len(shapes) == 1
    assert {"id", "op", "actor", "diff", "review", "revertable", "request_id"} <= next(iter(shapes))


def test_the_agent_edit_is_pending_in_the_full_log_and_in_the_queue(
    client: TestClient,  # noqa: F811
) -> None:
    mine, _theirs = _two_items_one_agent_edit(client)
    everything = _changes(client)["items"]
    edit = next(c for c in everything if c["item_id"] == mine and c["op"] == "update_item")
    assert edit["review"] == "pending" and edit["revertable"] is True
    queue = _changes(client, review="pending")
    assert [c["id"] for c in queue["items"]] == [edit["id"]] and queue["total"] == 1
    assert _changes(client)["total"] is None


def test_an_items_history_is_that_item_only(client: TestClient) -> None:  # noqa: F811
    mine, theirs = _two_items_one_agent_edit(client)
    history = _changes(client, item_id=mine)["items"]
    assert {c["item_id"] for c in history} == {mine}
    assert [c["op"] for c in history] == ["update_item", "add_item"]
    assert theirs not in {c["item_id"] for c in history}


def test_a_cursor_belongs_to_its_filter(client: TestClient) -> None:  # noqa: F811
    mine, _theirs = _two_items_one_agent_edit(client)
    cursor = _changes(client, item_id=mine, limit=1)["next_cursor"]
    assert cursor
    r = client.get(f"{P}/changes", params={"cursor": cursor}, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == "cursor"


def test_bad_filters_are_refused(client: TestClient) -> None:  # noqa: F811
    for params, field in (({"review": "done"}, "review"), ({"days": 0}, "days")):
        r = client.get(f"{P}/changes", params=params, headers=H)
        assert r.status_code == 422 and r.json()["details"]["field"] == field
    missing = client.get(f"{P}/changes", params={"item_id": "01NOSUCHITEM000000000000"}, headers=H)
    assert missing.status_code == 404


def test_the_old_change_lists_are_gone(client: TestClient) -> None:  # noqa: F811
    mine, _theirs = _two_items_one_agent_edit(client)
    for path in ("/activity/feed", "/inbox/changes", f"/items/{mine}/history"):
        assert client.get(f"{P}{path}", headers=H).status_code in (404, 405), path
    assert client.get(f"{P}/queries/recent-activity", headers=H).status_code in (404, 405)
