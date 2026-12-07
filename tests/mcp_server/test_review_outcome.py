"""An agent sees the review outcome of its change, and one request is one review entry."""

from __future__ import annotations

from veloce import TestClient

from notesmcp.security.scope import Actor, acting_as
from tests.mcp_server._helpers import make_server, make_service, mcp_call
from tests.web.conftest import client  # noqa: F401

AGENT = Actor(prefix="nmk_agent", label="agent", scope="write")
H = {"X-Requested-With": "NotesMCP"}


async def _agent_edit():  # type: ignore[no-untyped-def]
    svc = await make_service()
    server = await make_server(svc)
    item = await mcp_call(server, "create_item", title="t", is_task=True)
    with acting_as(AGENT):
        await mcp_call(server, "update_item", item_id=item["id"], title="t2")
    return svc, server, item["id"]


async def test_an_agent_change_shows_as_pending_then_accepted() -> None:
    svc, server, item_id = await _agent_edit()
    with acting_as(AGENT):
        change = (await mcp_call(server, "list_item_history", item_id=item_id))["items"][0]
    assert change["review"] == "pending" and change["diff"]["title"] == ["t", "t2"]
    await svc.accept_change(change["change_id"])
    with acting_as(AGENT):
        change = (await mcp_call(server, "list_item_history", item_id=item_id))["items"][0]
    assert change["review"] == "accepted"


async def test_a_reverted_change_shows_as_reverted() -> None:
    svc, server, item_id = await _agent_edit()
    change = (await mcp_call(server, "list_item_history", item_id=item_id))["items"][0]
    await svc.revert_change(change["change_id"])
    history = (await mcp_call(server, "list_item_history", item_id=item_id))["items"]
    assert next(c for c in history if c["change_id"] == change["change_id"])["review"] == (
        "reverted"
    )


async def test_a_person_edit_has_no_review_state() -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await mcp_call(server, "create_item", title="t")
    await mcp_call(server, "update_item", item_id=item["id"], title="t2")
    changes = (await mcp_call(server, "list_item_history", item_id=item["id"]))["items"]
    assert all(c["review"] is None for c in changes)


def test_one_update_item_request_is_one_inbox_entry(client: TestClient) -> None:  # noqa: F811
    import asyncio

    from notesmcp.security import api_keys as ak

    svc = client.app.state.service
    token = asyncio.run(ak.mint(svc.cache, label="bot", scope="write", kind="agent")).token
    item = client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=H).json()
    r = client.patch(
        f"/api/v1/items/{item['id']}",
        json={"title": "t2", "due": "2030-01-01", "add_tags": ["x"]},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    changes = client.get("/api/v1/inbox/changes", headers=H).json()["items"]
    mine = [c for c in changes if c["item_id"] == item["id"]]
    assert len(mine) == 1
    assert set(mine[0]["diff"]) == {"title", "due_at", "tags"}


def test_separate_requests_stay_separate_entries(client: TestClient) -> None:  # noqa: F811
    import asyncio

    from notesmcp.security import api_keys as ak

    svc = client.app.state.service
    token = asyncio.run(ak.mint(svc.cache, label="bot", scope="write", kind="agent")).token
    auth = {**H, "Authorization": f"Bearer {token}"}
    item = client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=H).json()
    client.patch(f"/api/v1/items/{item['id']}", json={"title": "t2"}, headers=auth)
    client.patch(f"/api/v1/items/{item['id']}", json={"title": "t3"}, headers=auth)
    changes = client.get("/api/v1/inbox/changes", headers=H).json()["items"]
    assert len([c for c in changes if c["item_id"] == item["id"]]) == 2


def test_reverting_the_grouped_entry_undoes_every_field(client: TestClient) -> None:  # noqa: F811
    import asyncio

    from notesmcp.security import api_keys as ak

    svc = client.app.state.service
    token = asyncio.run(ak.mint(svc.cache, label="bot", scope="write", kind="agent")).token
    item = client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=H).json()
    client.patch(
        f"/api/v1/items/{item['id']}",
        json={"title": "t2", "due": "2030-01-01", "add_tags": ["x"]},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    change = client.get("/api/v1/inbox/changes", headers=H).json()["items"][0]
    assert client.post(f"/api/v1/inbox/changes/{change['id']}/revert", headers=H).status_code == 200
    after = client.get(f"/api/v1/items/{item['id']}", headers=H).json()
    assert after["item"]["title"] == "t" and after["item"]["due_at"] is None
    assert after["tag_names"] == []
