"""Comments kept by this server on local items and records; their author edits or deletes them."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
LEAD = {
    "name": "Lead",
    "purpose": "leads",
    "fields": [{"name": "name", "kind": "text", "required": True}],
    "key_fields": ["name"],
    "mode": "enforce",
}


def _item(client: TestClient, title: str = "Plan") -> str:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H)
    return str(r.json()["id"])


def _record(client: TestClient) -> str:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "Sales"}, headers=H).json()["id"]
    client.post("/api/v1/record-types", json={"project_id": project, "definition": LEAD}, headers=H)
    r = client.post(
        "/api/v1/records",
        json={"project_id": project, "type_name": "Lead", "values": {"name": "Acme"}},
        headers=H,
    )
    return str(r.json()["record"]["id"])


def _writer(client: TestClient, label: str) -> dict[str, str]:  # noqa: F811
    token = asyncio.run(ak.mint(client.app.state.service.cache, label=label, scope="write")).token
    return {**H, "Authorization": f"Bearer {token}"}


def _comment(
    web: TestClient, thread: str, *, json: dict[str, Any], headers: dict[str, str] = H
) -> Any:
    """POST /comments to the item or record whose thread is ``thread`` (…/items/{id}/comments)."""
    kind, target = thread.split("/")[-3:-1]
    target_key = "item_id" if kind == "items" else "record_id"
    return web.post("/api/v1/comments", json={target_key: target, **json}, headers=headers)


def _bodies(client: TestClient, path: str) -> list[str]:  # noqa: F811
    return [c["body"] for c in client.get(path, headers=H).json()["items"]]


def test_a_local_item_keeps_its_comments_oldest_first(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    first = _comment(client, f"/api/v1/items/{item}/comments", json={"body": "First"}, headers=H)
    _comment(client, f"/api/v1/items/{item}/comments", json={"body": "Second"}, headers=H)
    assert first.status_code == 201, first.text
    made = first.json()
    assert made["id"] and made["editable"] is True and made["edited"] is False
    assert made["author_kind"] == "person"
    listed = client.get(f"/api/v1/items/{item}/comments", headers=H).json()
    assert listed["source"] == "local" and listed["kept"] is True
    assert [c["body"] for c in listed["items"]] == ["First", "Second"]
    can = client.get(f"/api/ui/items/{item}/view", headers=H).json()["can"]
    assert can["comments"] is True and can["add_comment"] is True


def test_a_retried_comment_with_the_same_key_posts_once(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    path = f"/api/v1/items/{item}/comments"
    a = _comment(client, path, json={"body": "Once", "idempotency_key": "k-1"}, headers=H).json()
    b = _comment(client, path, json={"body": "Once", "idempotency_key": "k-1"}, headers=H).json()
    assert a["id"] == b["id"]
    assert _bodies(client, path) == ["Once"]
    other = _comment(client, path, json={"body": "Other", "idempotency_key": "k-1"}, headers=H)
    assert other.status_code == 409


def test_a_comment_is_edited_deleted_and_restored(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    path = f"/api/v1/items/{item}/comments"
    cid = _comment(client, path, json={"body": "Draft"}, headers=H).json()["id"]
    edited = client.patch(f"{path}/{cid}", json={"body": "Final"}, headers=H).json()
    assert edited["body"] == "Final" and edited["edited"] is True
    assert client.delete(f"{path}/{cid}", headers=H).status_code == 204
    assert _bodies(client, path) == []
    assert client.delete(f"{path}/{cid}", headers=H).status_code == 404
    back = client.post(f"{path}/{cid}/restore", headers=H)
    assert back.status_code == 200 and back.json()["body"] == "Final"
    assert _bodies(client, path) == ["Final"]


def test_a_comment_is_reached_only_through_its_own_item(client: TestClient) -> None:  # noqa: F811
    item, other = _item(client), _item(client, "Other")
    cid = _comment(
        client, f"/api/v1/items/{item}/comments", json={"body": "Mine"}, headers=H
    ).json()["id"]
    r = client.patch(f"/api/v1/items/{other}/comments/{cid}", json={"body": "x"}, headers=H)
    assert r.status_code == 404


def test_only_the_author_or_the_owner_changes_a_comment(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    path = f"/api/v1/items/{item}/comments"
    alice, bob = _writer(client, "alice"), _writer(client, "bob")
    made = _comment(client, path, json={"body": "From Alice"}, headers=alice).json()
    assert made["author"] == "alice" and made["author_kind"] == "agent"
    seen_by_bob = client.get(path, headers=bob).json()["items"][0]
    assert seen_by_bob["editable"] is False
    refused = client.patch(f"{path}/{made['id']}", json={"body": "Bob was here"}, headers=bob)
    assert refused.status_code == 403 and refused.json()["code"] == "not_comment_author"
    assert client.delete(f"{path}/{made['id']}", headers=bob).status_code == 403
    assert (
        client.patch(f"{path}/{made['id']}", json={"body": "Ok"}, headers=alice).status_code == 200
    )
    assert client.delete(f"{path}/{made['id']}", headers=H).status_code == 204


def test_an_empty_or_huge_comment_is_refused(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    path = f"/api/v1/items/{item}/comments"
    assert _comment(client, path, json={"body": "   "}, headers=H).status_code == 422
    assert _comment(client, path, json={"body": "x" * 16_001}, headers=H).status_code == 422
    cid = _comment(client, path, json={"body": "ok"}, headers=H).json()["id"]
    assert client.patch(f"{path}/{cid}", json={"body": ""}, headers=H).status_code == 422
    assert _bodies(client, path) == ["ok"]


def test_a_mention_in_a_kept_comment_finds_the_item(client: TestClient) -> None:  # noqa: F811
    item = _item(client, "Ship it")
    path = f"/api/v1/items/{item}/comments"
    cid = _comment(client, path, json={"body": "Ask @[Mira](person:mira)"}, headers=H).json()["id"]

    def found() -> list[str]:
        r = client.get("/api/v1/queries/search?q=mention:mira", headers=H).json()
        return [i["id"] for i in r["items"]]

    assert found() == [item]
    client.delete(f"{path}/{cid}", headers=H)
    assert found() == []


def test_a_record_keeps_comments_until_it_is_deleted(client: TestClient) -> None:  # noqa: F811
    record = _record(client)
    path = f"/api/v1/records/{record}/comments"
    made = _comment(client, path, json={"body": "Called them"}, headers=H)
    assert made.status_code == 201, made.text
    cid = made.json()["id"]
    assert client.patch(f"{path}/{cid}", json={"body": "Called twice"}, headers=H).json()["edited"]
    assert _bodies(client, path) == ["Called twice"]
    assert client.delete(f"/api/v1/records/{record}", headers=H).status_code == 204
    assert client.get(path, headers=H).status_code == 404
    cache = client.app.state.service.cache
    assert asyncio.run(cache.get_kept_comment(cid)) is None


def test_purging_an_item_removes_its_comments(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    cid = _comment(
        client, f"/api/v1/items/{item}/comments", json={"body": "Gone"}, headers=H
    ).json()["id"]
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=H)
    assert client.post("/api/v1/archive/purge", json={"ids": [item]}, headers=H).status_code == 200
    assert asyncio.run(client.app.state.service.cache.get_kept_comment(cid)) is None


def test_the_export_carries_kept_comments_but_not_deleted_ones(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    path = f"/api/v1/items/{item}/comments"
    _comment(client, path, json={"body": "Keep me"}, headers=H)
    gone = _comment(client, path, json={"body": "Drop me"}, headers=H).json()["id"]
    client.delete(f"{path}/{gone}", headers=H)
    body = json.loads(client.get("/api/v1/export", headers=H).body)
    assert body["export_version"] == 3
    assert [c["body"] for c in body["comments"]] == ["Keep me"]
    assert body["comments"][0]["target_kind"] == "item"


def _post_comments(client: TestClient, path: str, count: int) -> None:  # noqa: F811
    for n in range(1, count + 1):
        assert _comment(client, path, json={"body": f"c{n}"}, headers=H).status_code == 201


def test_a_long_thread_pages_back_to_its_first_comment(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    path = f"/api/v1/items/{item}/comments"
    _post_comments(client, path, 105)
    first = client.get(path, params={"limit": 500}, headers=H).json()
    assert first["limit"] == 100 and first["total"] == 105
    assert [c["body"] for c in first["items"]] == [f"c{n}" for n in range(6, 106)]
    older = client.get(path, params={"cursor": first["next_cursor"]}, headers=H).json()
    assert [c["body"] for c in older["items"]] == ["c1", "c2", "c3", "c4", "c5"]
    assert older["next_cursor"] is None and older["total"] == 105


def test_a_record_thread_pages_too(client: TestClient) -> None:  # noqa: F811
    record = _record(client)
    path = f"/api/v1/records/{record}/comments"
    _post_comments(client, path, 5)
    first = client.get(path, params={"limit": 2}, headers=H).json()
    second = client.get(path, params={"limit": 2, "cursor": first["next_cursor"]}, headers=H)
    third = client.get(path, params={"limit": 2, "cursor": second.json()["next_cursor"]}, headers=H)
    pages = [first, second.json(), third.json()]
    assert [[c["body"] for c in p["items"]] for p in pages] == [["c4", "c5"], ["c2", "c3"], ["c1"]]
    assert pages[-1]["next_cursor"] is None and first["total"] == 5


def test_a_cursor_from_another_thread_is_refused(client: TestClient) -> None:  # noqa: F811
    one, other = _item(client, "One"), _item(client, "Other")
    _post_comments(client, f"/api/v1/items/{one}/comments", 3)
    cursor = client.get(f"/api/v1/items/{one}/comments", params={"limit": 1}, headers=H).json()[
        "next_cursor"
    ]
    r = client.get(f"/api/v1/items/{other}/comments", params={"cursor": cursor}, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == "cursor"


def test_an_upper_case_json_content_type_still_meets_the_action_gate(
    client: TestClient,  # noqa: F811
) -> None:
    """The gate read the body only for a lowercase "json" Content-Type, so application/JSON
    passed a write_comment-only key through to deleting its own comment (CodeRabbit on #243)."""
    item = client.post("/api/v1/items", json={"title": "kept"}, headers=H).json()["id"]
    token = asyncio.run(
        ak.mint(
            client.app.state.service.cache,
            label="limited",
            actions=["write_comment"],
            known_actions=frozenset({"write_comment"}),
        )
    ).token
    limited = {**H, "Authorization": f"Bearer {token}"}
    posted = client.post(
        "/api/v1/comments", json={"item_id": item, "body": "note"}, headers=limited
    ).json()
    r = client.post(
        "/api/v1/comments",
        content=json.dumps({"item_id": item, "comment_id": posted["id"], "deleted": True}),
        headers={**limited, "Content-Type": "application/JSON"},
    )
    assert r.status_code == 403 and "action_not_allowed" in r.text
    thread = client.get(f"/api/v1/items/{item}/comments", headers=H).json()["items"]
    assert [c["body"] for c in thread] == ["note"]
