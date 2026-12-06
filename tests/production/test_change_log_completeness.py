"""Every way an agent can change an item is reviewable, and refusals do not pose as edits."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _key(client: TestClient, kind: str, scope: str, label: str) -> dict[str, str]:  # noqa: F811
    cache = client.app.state.service.cache
    minted = asyncio.run(ak.mint(cache, label=label, scope=scope, kind=kind))
    return {**H, "Authorization": f"Bearer {minted.token}"}


def _task(client: TestClient) -> str:  # noqa: F811
    return str(
        client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=H).json()["id"]
    )


def _view(client: TestClient, item: str) -> dict:  # noqa: F811
    view = client.get(f"/api/v1/items/{item}/view", headers=H).json()
    return view.get("item", view)


def _ops(client: TestClient) -> list[str]:  # noqa: F811
    return [c["op"] for c in client.get("/api/v1/inbox/changes").json()["items"]]


def test_an_agent_restoring_an_archived_item_lands_in_the_inbox_and_can_be_reverted(
    client: TestClient,  # noqa: F811
) -> None:
    item = _task(client)
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=H)
    agent = _key(client, "agent", "write", "bot")
    assert (
        client.patch(f"/api/v1/items/{item}", json={"archived": False}, headers=agent).status_code
        == 200
    )
    assert "restore_item" in _ops(client)
    change = next(
        c for c in client.get("/api/v1/inbox/changes").json()["items"] if c["op"] == "restore_item"
    )
    assert client.post(f"/api/v1/inbox/changes/{change['id']}/revert", headers=H).status_code == 200
    assert _view(client, item)["archived"] is True


def test_an_agent_unsnoozing_lands_in_the_inbox_and_can_be_reverted(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    until = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    client.patch(f"/api/v1/items/{item}", json={"snoozed_until": until}, headers=H)
    agent = _key(client, "agent", "write", "bot")
    assert (
        client.patch(
            f"/api/v1/items/{item}", json={"snoozed_until": None}, headers=agent
        ).status_code
        == 200
    )
    change = next(
        c for c in client.get("/api/v1/inbox/changes").json()["items"] if c["op"] == "unsnooze"
    )
    assert client.post(f"/api/v1/inbox/changes/{change['id']}/revert", headers=H).status_code == 200
    assert _view(client, item)["snoozed_until"] is not None


def test_a_person_restoring_an_item_is_not_queued_for_review(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=H)
    person = _key(client, "person", "write", "me")
    client.patch(f"/api/v1/items/{item}", json={"archived": False}, headers=person)
    assert _ops(client) == []


def test_a_refused_write_is_not_shown_as_the_items_last_change(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    editor = _key(client, "person", "write", "editor")
    client.patch(f"/api/v1/items/{item}", json={"title": "edited"}, headers=editor)
    viewer = _key(client, "person", "read", "viewer")
    assert (
        client.patch(f"/api/v1/items/{item}", json={"pinned": True}, headers=viewer).status_code
        == 403
    )
    last = client.get(f"/api/v1/items/{item}/view", headers=H).json()["last_changed"]
    assert last["actor"] == "editor"
    assert not last["op"].startswith("refused")


def test_a_refused_write_to_an_item_that_does_not_exist_is_not_logged(
    client: TestClient,  # noqa: F811
) -> None:
    viewer = _key(client, "person", "read", "viewer")
    gone = "01NOSUCHITEM00000000000000"
    assert (
        client.patch(f"/api/v1/items/{gone}", json={"archived": True}, headers=viewer).status_code
        == 403
    )
    feed = client.get("/api/v1/activity/feed", headers=H).json()["items"]
    assert not [e for e in feed if e.get("item_id") == gone]


def test_a_refused_write_to_a_real_item_is_still_recorded_in_the_activity_feed(
    client: TestClient,  # noqa: F811
) -> None:
    item = _task(client)
    viewer = _key(client, "person", "read", "viewer")
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=viewer)
    feed = client.get("/api/v1/activity/feed", headers=H).json()["items"]
    assert [e for e in feed if e.get("item_id") == item and "refused" in e.get("op", "")]


def test_a_refused_write_carries_the_request_id_so_it_can_be_traced(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    viewer = _key(client, "person", "read", "viewer")
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=viewer)
    cache = client.app.state.service.cache
    rows = asyncio.run(cache.list_item_changes(item))
    refused = [r for r in rows if str(r["op"]).startswith("refused:")]
    assert refused and all(r["request_id"] for r in refused)
