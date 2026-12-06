"""A link made on purpose survives body edits, and an archived blocker no longer blocks."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, *, body: str = "", task: bool = True) -> str:  # noqa: F811
    payload = {"title": title, "body": body, "is_task": task}
    return str(client.post("/api/v1/items", json=payload, headers=H).json()["id"])


def _outgoing(client: TestClient, item: str) -> list[str]:  # noqa: F811
    links = client.get(f"/api/v1/items/{item}/links", headers=H).json()["items"]
    return [link["item_id"] for link in links if link["direction"] == "outgoing"]


def _link(client: TestClient, source: str, target: str):  # noqa: F811
    body = {"from_item_id": source, "to_item_id": target, "link_type": "references"}
    return client.post("/api/v1/links/manage", json={"action": "add", **body}, headers=H)


def test_a_link_made_by_hand_survives_the_wiki_link_leaving_the_body(
    client: TestClient,  # noqa: F811
) -> None:
    target = _make(client, "Target page")
    source = _make(client, "Source", body="see [[Target page]]")
    assert _outgoing(client, source) == [target]
    assert _link(client, source, target).status_code == 200
    client.patch(f"/api/v1/items/{source}", json={"body": "no more wiki"}, headers=H)
    assert _outgoing(client, source) == [target]


def test_a_wiki_link_alone_still_goes_when_the_text_does(client: TestClient) -> None:  # noqa: F811
    target = _make(client, "Target page")
    source = _make(client, "Source", body="see [[Target page]]")
    assert _outgoing(client, source) == [target]
    client.patch(f"/api/v1/items/{source}", json={"body": "gone"}, headers=H)
    assert _outgoing(client, source) == []


def test_a_link_made_by_hand_can_still_be_removed(client: TestClient) -> None:  # noqa: F811
    target = _make(client, "Target page")
    source = _make(client, "Source", body="see [[Target page]]")
    _link(client, source, target)
    body = {"from_item_id": source, "to_item_id": target, "link_type": "references"}
    assert (
        client.post("/api/v1/links/manage", json={"action": "remove", **body}, headers=H).json()[
            "removed"
        ]
        is True
    )
    assert _outgoing(client, source) == []


def _depends(client: TestClient, blocker: str, blocked: str) -> None:  # noqa: F811
    body = {"blocker_id": blocker, "blocked_id": blocked}
    assert (
        client.post(
            "/api/v1/dependencies/manage", json={"action": "add", **body}, headers=H
        ).status_code
        == 200
    )


def test_an_archived_blocker_does_not_stop_a_task_being_completed(
    client: TestClient,  # noqa: F811
) -> None:
    blocker = _make(client, "old blocker")
    task = _make(client, "the task")
    _depends(client, blocker, task)
    client.patch(f"/api/v1/items/{blocker}", json={"archived": True}, headers=H)
    assert client.patch(f"/api/v1/items/{task}", json={"done": True}, headers=H).status_code == 200


def test_an_open_blocker_still_stops_it(client: TestClient) -> None:  # noqa: F811
    blocker = _make(client, "open blocker")
    task = _make(client, "the task")
    _depends(client, blocker, task)
    refused = client.patch(f"/api/v1/items/{task}", json={"done": True}, headers=H)
    assert refused.status_code == 409
    assert refused.json()["code"] == "blocked_by_dependencies"
