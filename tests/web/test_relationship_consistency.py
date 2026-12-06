"""Links, dependencies and project moves answer consistently, and no-ops leave no history."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1"


def _make(client: TestClient, title: str, *, task: bool = True) -> str:  # noqa: F811
    r = client.post(f"{P}/items", json={"title": title, "is_task": task}, headers=H)
    return str(r.json()["id"])


def _history_ops(client: TestClient, item: str) -> list[str]:  # noqa: F811
    body = client.get(f"{P}/items/{item}/history", headers=H).json()
    return [str(c["op"]) for c in body.get("history", body.get("changes", []))]


def _dep(client: TestClient, op: str, blocker: str, blocked: str):  # noqa: F811
    body = {"blocker_id": blocker, "blocked_id": blocked}
    return client.post(f"{P}/dependencies/manage", json={"action": op, **body}, headers=H)


# --- links of an unknown item ------------------------------------------------------------


def test_links_of_an_unknown_item_are_not_found(client: TestClient) -> None:  # noqa: F811
    assert client.get(f"{P}/items/NOPE/links", headers=H).status_code == 404


def test_links_of_a_known_item_are_listed(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Has links")
    r = client.get(f"{P}/items/{item}/links", headers=H)
    assert r.status_code == 200 and r.json()["outgoing"] == []


# --- no-op dependency edits leave no history ---------------------------------------------


def test_adding_the_same_dependency_twice_logs_once(client: TestClient) -> None:  # noqa: F811
    a, b = _make(client, "A"), _make(client, "B")
    assert _dep(client, "add", a, b).status_code == 200
    assert _dep(client, "add", a, b).status_code == 200
    assert _history_ops(client, b).count("add_dependency") == 1


def test_removing_a_missing_dependency_logs_nothing(client: TestClient) -> None:  # noqa: F811
    a, b = _make(client, "A"), _make(client, "B")
    assert _dep(client, "remove", a, b).status_code == 200
    assert _dep(client, "remove", a, b).status_code == 200
    assert "remove_dependency" not in _history_ops(client, b)


def test_removing_a_real_dependency_is_logged(client: TestClient) -> None:  # noqa: F811
    a, b = _make(client, "A"), _make(client, "B")
    _dep(client, "add", a, b)
    _dep(client, "remove", a, b)
    assert _history_ops(client, b).count("remove_dependency") == 1


# --- ready and blocked agree about an archived blocker -----------------------------------


def _found(client: TestClient, params: dict[str, str]) -> set[str]:  # noqa: F811
    r = client.get(f"{P}/queries/find-items", params=params, headers=H)
    return {str(i["id"]) for i in r.json()["items"]}


def test_an_archived_blocker_leaves_the_task_ready_not_blocked(client: TestClient) -> None:  # noqa: F811
    blocker, task = _make(client, "Blocker"), _make(client, "Task")
    _dep(client, "add", blocker, task)
    client.patch(f"{P}/items/{blocker}", json={"archived": True}, headers=H)
    assert task in _found(client, {"ready_only": "true", "is_task": "true"})
    search = client.get(f"{P}/queries/find-items", params={"text": "Task is:blocked"}, headers=H)
    assert task not in {str(i["id"]) for i in search.json()["items"]}


def test_a_live_blocker_keeps_the_task_blocked_and_not_ready(client: TestClient) -> None:  # noqa: F811
    blocker, task = _make(client, "Blocker"), _make(client, "Task")
    _dep(client, "add", blocker, task)
    assert task not in _found(client, {"ready_only": "true", "is_task": "true"})
    search = client.get(f"{P}/queries/find-items", params={"text": "Task is:blocked"}, headers=H)
    assert task in {str(i["id"]) for i in search.json()["items"]}


# --- '' means "no project" everywhere ------------------------------------------------------


def _project(client: TestClient, name: str, parent: str | None = None) -> str:  # noqa: F811
    body: dict[str, object] = {"name": name}
    if parent:
        body["parent_id"] = parent
    return str(
        client.post(f"{P}/projects/manage", json={"action": "create", **body}, headers=H).json()[
            "id"
        ]
    )


def test_move_with_an_empty_parent_moves_the_project_to_the_root(client: TestClient) -> None:  # noqa: F811
    parent = _project(client, "Parent")
    child = _project(client, "Child", parent)
    r = client.post(
        f"{P}/projects/manage",
        json={"action": "move", "project_id": child, "parent_id": ""},
        headers=H,
    )
    assert r.status_code == 200


def test_move_to_a_parent_that_does_not_exist_is_still_not_found(client: TestClient) -> None:  # noqa: F811
    child = _project(client, "Child")
    r = client.post(
        f"{P}/projects/manage",
        json={"action": "move", "project_id": child, "parent_id": "NOPE"},
        headers=H,
    )
    assert r.status_code == 404


def test_bulk_move_with_an_empty_project_matches_null(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Tagged")
    added = client.patch(f"{P}/items/{item}", json={"add_tags": ["bulk-root"]}, headers=H)
    tag_id = added.json()["tag_ids"][0]
    null = client.post(
        f"{P}/bulk/apply",
        json={"action": "move", "query": {"tag_ids": [tag_id]}, "project_id": None},
        headers=H,
    )
    empty = client.post(
        f"{P}/bulk/apply",
        json={"action": "move", "query": {"tag_ids": [tag_id]}, "project_id": ""},
        headers=H,
    )
    assert null.status_code == empty.status_code == 200


# --- tag changes leave one Activity entry --------------------------------------------------


def _activity_ops(client: TestClient) -> list[str]:  # noqa: F811
    r = client.get(f"{P}/activity/feed", headers=H)
    return [str(e["op"]) for e in r.json()["events"]]


def test_renaming_a_tag_logs_one_activity_entry(client: TestClient) -> None:  # noqa: F811
    first = _make(client, "One")
    second = _make(client, "Two")
    for item in (first, second):
        client.patch(f"{P}/items/{item}", json={"add_tags": ["rename-me"]}, headers=H)
    client.post(
        f"{P}/tags/manage",
        json={"action": "rename", "name": "rename-me", "new_name": "renamed"},
        headers=H,
    )
    assert _activity_ops(client).count("rename_tag") == 1
    assert "rename_tag" not in _history_ops(client, first)


def test_a_refused_tag_change_logs_nothing(client: TestClient) -> None:  # noqa: F811
    r = client.post(
        f"{P}/tags/manage",
        json={"action": "rename", "name": "no-such-tag", "new_name": "x"},
        headers=H,
    )
    assert r.status_code == 404
    assert "rename_tag" not in _activity_ops(client)


# --- accepting an entry that was never a queued change -------------------------------------


def test_accepting_a_refused_request_entry_is_a_conflict(client: TestClient) -> None:  # noqa: F811
    from notesmcp.security.scope import Actor, acting_as

    item = _make(client, "Target")
    cache = client.app.state.service.cache

    async def refuse() -> int:
        await cache.record_item_change(
            item_id=item,
            op="refused:pin:write",
            actor_prefix="reader",
            actor_label="reader",
            request_id=None,
            by_agent=True,
        )
        async with (
            cache.connect() as conn,
            conn.execute("SELECT MAX(id) AS id FROM item_changes") as cur,
        ):
            return int((await cur.fetchone())["id"])

    import asyncio

    with acting_as(Actor(prefix="local", label="local", scope="admin", kind="person")):
        change_id = asyncio.run(refuse())
        r = client.post(f"{P}/inbox/changes/{change_id}/accept", json={}, headers=H)
    assert r.status_code == 409


# --- search rows carry their tag ids --------------------------------------------------------


def test_a_search_hit_lists_the_item_tag_ids(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Findable zebra note")
    added = client.patch(f"{P}/items/{item}", json={"add_tags": ["striped"]}, headers=H)
    tag_id = added.json()["tag_ids"][0]
    hits = client.get(f"{P}/queries/find-items", params={"text": "zebra"}, headers=H).json()[
        "items"
    ]
    assert [h["tag_ids"] for h in hits if h["id"] == item] == [[tag_id]]


def test_an_untagged_search_hit_has_no_tag_ids(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Findable giraffe note")
    hits = client.get(f"{P}/queries/find-items", params={"text": "giraffe"}, headers=H).json()[
        "items"
    ]
    assert [h["tag_ids"] for h in hits if h["id"] == item] == [[]]


# --- a source that is not configured is a 409 (a state refusal), not a 503 ------------------


def test_syncing_an_unconfigured_source_is_a_clear_409(client: TestClient) -> None:  # noqa: F811
    r = client.post(f"{P}/sources/azure/sync", json={}, headers=H)
    assert r.status_code == 409
    assert r.json()["code"] == "source_not_configured"


def test_syncing_the_local_source_still_works(client: TestClient) -> None:  # noqa: F811
    r = client.post(f"{P}/sources/sync", json={"source": "local"}, headers=H)
    assert r.status_code == 200


# --- an Activity entry for an item that is gone still reads as a title --------------------


def test_activity_names_an_item_that_was_deleted_at_the_source(client: TestClient) -> None:  # noqa: F811
    cache = client.app.state.service.cache

    async def go() -> None:
        await cache.upsert_item(
            id="01GONE00000000000000000001", source="github", external_id="o/r#1", title="Doomed"
        )
        await cache.record_item_change(
            item_id="01GONE00000000000000000001",
            op="mark_done",
            actor_prefix="local",
            actor_label="local",
            request_id=None,
            by_agent=False,
        )
        await cache.remove_items_by_external_id(source="github", external_ids={"o/r#1"})

    asyncio.run(go())
    events = client.get(f"{P}/activity/feed", headers=H).json()["events"]
    titles = [e["item_title"] for e in events if e["item_id"] == "01GONE00000000000000000001"]
    assert titles == ["(deleted item)"]


def test_activity_keeps_the_title_of_an_item_that_still_exists(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Still here")
    client.patch(f"{P}/items/{item}", json={"done": True}, headers=H)
    events = client.get(f"{P}/activity/feed", headers=H).json()["events"]
    assert "Still here" in [e["item_title"] for e in events if e["item_id"] == item]


def test_activity_marks_an_item_that_is_gone_as_not_openable(client: TestClient) -> None:  # noqa: F811
    gone = _make(client, "Will vanish")
    client.patch(f"{P}/items/{gone}", json={"done": True}, headers=H)
    kept = _make(client, "Stays")
    client.patch(f"{P}/items/{kept}", json={"done": True}, headers=H)
    cache = client.app.state.service.cache

    async def drop() -> None:
        conn = cache._require_conn()
        await conn.execute("DELETE FROM items WHERE id = ?", (gone,))
        await conn.commit()

    asyncio.run(drop())
    events = client.get(f"{P}/activity/feed", headers=H).json()["events"]
    assert {e["item_exists"] for e in events if e["item_id"] == gone} == {False}
    assert {e["item_exists"] for e in events if e["item_id"] == kept} == {True}
