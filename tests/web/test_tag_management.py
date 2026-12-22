"""Renaming or merging a tag keeps names in one shape and keeps search in step."""

from __future__ import annotations

from urllib.parse import urlencode

from veloce import TestClient

from tests.web.conftest import client, tag_id  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, tags: list[str]) -> str:  # noqa: F811
    body = {"title": title, "is_task": True, "tags": tags}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _rename(client: TestClient, name: str, new_name: str, headers: dict[str, str] = H):  # noqa: F811
    url = f"/api/v1/tags/{tag_id(client, name, H)}"
    return client.patch(url, json={"name": new_name}, headers=headers)


def _merge(client: TestClient, name: str, into: str):  # noqa: F811
    """A merge is a rename onto a name another tag already has."""
    return _rename(client, name, into)


def _delete(client: TestClient, name: str):  # noqa: F811
    return client.delete(f"/api/v1/tags/{tag_id(client, name, H)}", headers=H)


def _tag_names(client: TestClient) -> list[str]:  # noqa: F811
    return [t["name"] for t in client.get("/api/v1/tags", headers=H).json()["items"]]


def _hits(client: TestClient, text: str) -> set[str]:  # noqa: F811
    query = urlencode({"q": text, "limit": 50})
    found = client.get(f"/api/v1/queries/search?{query}", headers=H).json()["items"]
    return {item["title"] for item in found}


def test_a_new_name_is_stored_in_the_same_shape_as_every_other_tag(
    client: TestClient,  # noqa: F811
) -> None:
    _make(client, "one", ["alpha"])
    assert _rename(client, "alpha", "Work Stuff").status_code == 200
    assert _tag_names(client) == ["work-stuff"]


def test_renaming_onto_an_existing_tags_name_merges_into_that_tag(
    client: TestClient,  # noqa: F811
) -> None:
    _make(client, "one", ["alpha"])
    _make(client, "two", ["beta"])
    r = _rename(client, "alpha", "BETA")
    assert r.status_code == 200
    (event,) = _tag_events(client)
    assert r.json() == {
        "id": tag_id(client, "beta", H),
        "name": "beta",
        "item_count": 2,
        "change_id": event["id"],
    }
    assert event["op"] == "merge_tag" and _tag_names(client) == ["beta"]


def test_the_separate_merge_route_is_gone(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha"])
    _make(client, "two", ["beta"])
    url = f"/api/v1/tags/{tag_id(client, 'alpha', H)}/merge"
    r = client.post(url, json={"into_id": tag_id(client, "beta", H)}, headers=H)
    assert r.status_code in (404, 405)
    assert sorted(_tag_names(client)) == ["alpha", "beta"]


def test_a_blank_new_name_is_refused(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha"])
    assert _rename(client, "alpha", "   ").status_code == 422
    assert _tag_names(client) == ["alpha"]


def test_search_follows_a_rename(client: TestClient) -> None:  # noqa: F811
    _make(client, "tagged", ["ftsold"])
    assert _hits(client, "ftsold") == {"tagged"}
    _rename(client, "ftsold", "ftsnew")
    assert _hits(client, "ftsold") == set()
    assert _hits(client, "ftsnew") == {"tagged"}


def test_search_follows_a_merge(client: TestClient) -> None:  # noqa: F811
    _make(client, "moved", ["msrc"])
    _make(client, "stayed", ["mdst"])
    _merge(client, "msrc", "mdst")
    assert _hits(client, "msrc") == set()
    assert _hits(client, "mdst") == {"moved", "stayed"}


def test_adding_the_new_name_later_finds_the_same_tag(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "one", ["alpha"])
    _rename(client, "alpha", "Work Stuff")
    other = _make(client, "two", [])
    client.patch(f"/api/v1/items/{other}", json={"add_tags": ["Work Stuff"]}, headers=H)
    assert _tag_names(client) == ["work-stuff"]
    assert item != other


def _tag_events(client: TestClient) -> list[dict]:  # noqa: F811
    events = client.get("/api/v1/changes", headers=H).json()["items"]
    return [e for e in events if e["op"].endswith("_tag")]


def test_a_rename_that_only_changes_case_changes_nothing_and_logs_nothing(
    client: TestClient,  # noqa: F811
) -> None:
    _make(client, "one", ["alpha"])
    r = _rename(client, "alpha", "Alpha")
    assert r.status_code == 200 and r.json()["name"] == "alpha"
    assert _tag_names(client) == ["alpha"] and _tag_events(client) == []


def test_a_rename_answers_the_renamed_tag(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha"])
    assert _rename(client, "alpha", "beta").json() == {
        "id": tag_id(client, "beta", H),
        "name": "beta",
        "item_count": 1,
        "change_id": _tag_events(client)[0]["id"],
    }


def test_tag_changes_in_activity_show_the_old_and_new_name(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha", "gamma"])
    _make(client, "two", ["delta"])
    _rename(client, "alpha", "beta")
    _merge(client, "beta", "gamma")
    _delete(client, "delta")
    names = {e["op"]: e["diff"]["name"] for e in _tag_events(client)}
    assert names == {
        "rename_tag": ["alpha", "beta"],
        "merge_tag": ["beta", "gamma"],
        "delete_tag": ["delta", None],
    }


def test_an_agents_tag_change_is_shown_and_undoable_but_not_queued_for_review(
    client: TestClient,  # noqa: F811
) -> None:
    import asyncio

    from notesmcp.security import api_keys as ak

    _make(client, "one", ["alpha"])
    agent = asyncio.run(ak.mint(client.app.state.service.cache, label="bot", scope="write"))
    headers = {**H, "Authorization": f"Bearer {agent.token}"}
    assert _rename(client, "alpha", "beta", headers).status_code == 200
    (event,) = _tag_events(client)
    assert event["is_agent"] and event["diff"] == {"name": ["alpha", "beta"]}
    assert event["revertable"] is True
    assert client.get("/api/v1/changes?review=pending", headers=H).json()["total"] == 0
    assert client.post(f"/api/v1/changes/{event['id']}/revert", headers=H).status_code == 200
    assert tag_id(client, "alpha", H)
