"""Renaming or merging a tag keeps names in one shape and keeps search in step."""

from __future__ import annotations

from urllib.parse import urlencode

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, tags: list[str]) -> str:  # noqa: F811
    body = {"title": title, "is_task": True, "tags": tags}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _manage(client: TestClient, action: str, name: str, new_name: str | None = None):  # noqa: F811
    body = {"action": action, "name": name, "new_name": new_name}
    return client.post("/api/v1/tags/manage", json=body, headers=H)


def _tag_names(client: TestClient) -> list[str]:  # noqa: F811
    return [t["name"] for t in client.post("/api/v1/tags/list", headers=H).json()["tags"]]


def _hits(client: TestClient, text: str) -> set[str]:  # noqa: F811
    query = urlencode({"text": text, "limit": 50})
    found = client.get(f"/api/v1/queries/find-items?{query}", headers=H).json()["items"]
    return {item["title"] for item in found}


def test_a_new_name_is_stored_in_the_same_shape_as_every_other_tag(
    client: TestClient,  # noqa: F811
) -> None:
    _make(client, "one", ["alpha"])
    assert _manage(client, "rename", "alpha", "Work Stuff").status_code == 200
    assert _tag_names(client) == ["work-stuff"]


def test_the_old_name_can_be_given_in_any_case(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha"])
    assert _manage(client, "rename", "ALPHA", "beta").status_code == 200
    assert _tag_names(client) == ["beta"]


def test_renaming_onto_a_case_variant_of_an_existing_tag_is_a_conflict(
    client: TestClient,  # noqa: F811
) -> None:
    _make(client, "one", ["alpha"])
    _make(client, "two", ["beta"])
    assert _manage(client, "rename", "alpha", "BETA").status_code == 409
    assert sorted(_tag_names(client)) == ["alpha", "beta"]


def test_a_blank_new_name_is_refused(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha"])
    assert _manage(client, "rename", "alpha", "   ").status_code == 422
    assert _tag_names(client) == ["alpha"]


def test_search_follows_a_rename(client: TestClient) -> None:  # noqa: F811
    _make(client, "tagged", ["ftsold"])
    assert _hits(client, "ftsold") == {"tagged"}
    _manage(client, "rename", "ftsold", "ftsnew")
    assert _hits(client, "ftsold") == set()
    assert _hits(client, "ftsnew") == {"tagged"}


def test_search_follows_a_merge(client: TestClient) -> None:  # noqa: F811
    _make(client, "moved", ["msrc"])
    _make(client, "stayed", ["mdst"])
    _manage(client, "merge", "msrc", "mdst")
    assert _hits(client, "msrc") == set()
    assert _hits(client, "mdst") == {"moved", "stayed"}


def test_adding_the_new_name_later_finds_the_same_tag(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "one", ["alpha"])
    _manage(client, "rename", "alpha", "Work Stuff")
    other = _make(client, "two", [])
    client.patch(f"/api/v1/items/{other}", json={"add_tags": ["Work Stuff"]}, headers=H)
    assert _tag_names(client) == ["work-stuff"]
    assert item != other


def _tag_events(client: TestClient) -> list[dict]:  # noqa: F811
    events = client.get("/api/v1/activity/feed", headers=H).json()["events"]
    return [e for e in events if e["op"].endswith("_tag")]


def test_a_rename_that_only_changes_case_changes_nothing_and_logs_nothing(
    client: TestClient,  # noqa: F811
) -> None:
    _make(client, "one", ["alpha"])
    r = _manage(client, "rename", "alpha", "Alpha")
    assert r.status_code == 200 and r.json()["changed"] is False
    assert _tag_names(client) == ["alpha"] and _tag_events(client) == []


def test_a_real_rename_reports_a_change(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha"])
    assert _manage(client, "rename", "alpha", "beta").json()["changed"] is True


def test_tag_changes_in_activity_show_the_old_and_new_name(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha", "gamma"])
    _make(client, "two", ["delta"])
    _manage(client, "rename", "alpha", "beta")
    _manage(client, "merge", "beta", "gamma")
    _manage(client, "delete", "delta")
    diffs = {e["op"]: e["diff"] for e in _tag_events(client)}
    assert diffs == {
        "rename_tag": {"name": ["alpha", "beta"]},
        "merge_tag": {"name": ["beta", "gamma"]},
        "delete_tag": {"name": ["delta", None]},
    }


def test_an_agents_tag_change_is_shown_but_not_queued_for_review(
    client: TestClient,  # noqa: F811
) -> None:
    import asyncio

    from notesmcp.security import api_keys as ak

    _make(client, "one", ["alpha"])
    agent = asyncio.run(ak.mint(client.app.state.service.cache, label="bot", scope="write"))
    headers = {**H, "Authorization": f"Bearer {agent.token}"}
    body = {"action": "rename", "name": "alpha", "new_name": "beta"}
    assert client.post("/api/v1/tags/manage", json=body, headers=headers).status_code == 200
    (event,) = _tag_events(client)
    assert event["is_agent"] and event["diff"] == {"name": ["alpha", "beta"]}
    assert event["revertable"] is False
    assert client.get("/api/v1/inbox/changes", headers=H).json()["count"] == 0
