"""A write refused for lack of scope leaves a trace in Activity and changes nothing."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _reader(client: TestClient, label: str = "ci-agent") -> dict[str, str]:  # noqa: F811
    token = asyncio.run(ak.mint(client.app.state.service.cache, label=label, scope="read")).token
    return {**H, "Authorization": f"Bearer {token}"}


def _item(client: TestClient) -> str:  # noqa: F811
    return str(
        client.post(
            "/api/v1/items", json={"title": "PCI scan fixes", "is_task": True}, headers=H
        ).json()["id"]
    )


def _refusals(client: TestClient) -> list[dict]:  # noqa: F811
    events = client.get("/api/v1/changes", headers=H).json()["items"]
    return [e for e in events if e["refused"]]


def test_a_read_only_key_closing_an_item_is_refused_and_recorded(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    r = client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=_reader(client))
    assert r.status_code == 403
    (event,) = _refusals(client)
    assert event["actor"] == "ci-agent" and event["op"] == "refused:update_item:write"
    assert event["needed"] == "write" and event["item_title"] == "PCI scan fixes"
    assert event["diff"] is None and event["revertable"] is False


def test_nothing_changed_on_the_item(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=_reader(client))
    assert client.get(f"/api/v1/items/{item}", headers=H).json()["item"]["done"] is False


def test_a_refused_archive_is_logged_as_the_edit_it_was(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    reader = _reader(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "x"}, headers=reader)
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=reader)
    ops = sorted(e["op"] for e in _refusals(client))
    assert ops == ["refused:update_item:write", "refused:update_item:write"]


def test_a_refusal_is_not_a_pending_review(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=_reader(client))
    assert client.get("/api/v1/changes?review=pending", headers=H).json()["items"] == []
    assert client.get("/api/ui/nav/counts", headers=H).json()["review"] == 0


def test_reads_by_the_same_key_leave_no_refusal(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    assert client.get(f"/api/v1/items/{item}", headers=_reader(client)).status_code == 200
    assert _refusals(client) == []


def test_a_key_that_may_write_is_not_recorded_as_refused(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    token = asyncio.run(
        ak.mint(client.app.state.service.cache, label="writer", scope="write")
    ).token
    r = client.patch(
        f"/api/v1/items/{item}",
        json={"done": True},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200 and _refusals(client) == []


def test_a_refused_write_to_a_path_without_an_item_is_still_a_403_and_unlogged(
    client: TestClient,  # noqa: F811
) -> None:
    r = client.post("/api/v1/items", json={"title": "x"}, headers=_reader(client))
    assert r.status_code == 403 and _refusals(client) == []
