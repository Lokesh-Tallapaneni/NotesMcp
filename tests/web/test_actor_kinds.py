"""Change entries say who made them; only agents' changes wait in the review list."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
def setup() -> tuple[TestClient, AggregatorService, dict[str, str]]:
    svc = asyncio.run(_build_aggregator())
    agent = asyncio.run(ak.mint(svc.cache, label="claude-laptop", kind="agent"))
    person = asyncio.run(ak.mint(svc.cache, label="my phone", kind="person"))
    tokens = {"agent": agent.token, "person": person.token}
    return TestClient(create_app(service=svc)), svc, tokens


def _as(token: str) -> dict[str, str]:
    return {**H, "Authorization": f"Bearer {token}"}


def _write(client: TestClient, token: str, title: str) -> str:
    item = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=_as(token))
    assert item.status_code == 201, item.text
    item_id = str(item.json()["id"])
    r = client.patch(f"/api/v1/items/{item_id}", json={"title": title + " v2"}, headers=_as(token))
    assert r.status_code == 200, r.text
    return item_id


def test_a_person_keys_writes_never_wait_for_review(setup) -> None:
    client, _svc, tokens = setup
    _write(client, tokens["person"], "From my phone")
    agent_item = _write(client, tokens["agent"], "From the agent")
    review = client.get("/api/v1/changes?review=pending", headers=H).json()
    assert review["items"] and {c["item_id"] for c in review["items"]} == {agent_item}
    assert all(c["actor_kind"] == "agent" for c in review["items"])
    assert review["total"] == len(review["items"])
    assert client.get("/api/ui/nav/counts", headers=H).json()["review"] == review["total"]


def test_change_entries_say_whether_the_item_is_a_task_or_a_note(setup) -> None:
    client, _svc, tokens = setup
    task = _write(client, tokens["agent"], "A task")
    note = client.post("/api/v1/items", json={"title": "A note"}, headers=_as(tokens["agent"]))
    note_id = str(note.json()["id"])
    review = client.get("/api/v1/changes?review=pending", headers=H).json()["items"]
    feed = client.get("/api/v1/changes", headers=H).json()["items"]
    for entries in (review, feed):
        kinds = {e["item_id"]: e["is_task"] for e in entries}
        assert kinds[task] is True and kinds[note_id] is False
    client.patch(f"/api/v1/items/{note_id}", json={"archived": True}, headers=H)
    client.delete(f"/api/v1/items/{note_id}", headers=H)
    gone = [
        e
        for e in client.get("/api/v1/changes", headers=H).json()["items"]
        if e["item_id"] == note_id
    ]
    assert all(e["is_task"] in (None, False) for e in gone)


def test_activity_and_history_name_the_kind_of_actor(setup) -> None:
    client, _svc, tokens = setup
    mine = _write(client, tokens["person"], "Mine")
    theirs = _write(client, tokens["agent"], "Theirs")
    client.post("/api/v1/items", json={"title": "Browser"}, headers=H)
    events = client.get("/api/v1/changes", headers=H).json()["items"]
    kinds = {(e["item_id"], e["actor_kind"], e["actor"]) for e in events}
    assert (mine, "person", "my phone") in kinds and (theirs, "agent", "claude-laptop") in kinds
    assert all(e["is_agent"] == (e["actor_kind"] == "agent") for e in events)
    history = client.get(f"/api/v1/changes?item_id={mine}", headers=H).json()["items"]
    assert {c["actor_kind"] for c in history} == {"person"}
    assert {c["actor"] for c in history} == {"my phone"}


def test_only_the_servers_housekeeping_is_system(setup) -> None:
    from notesmcp.aggregator.archive_purge import purge_items

    client, svc, _tokens = setup
    item = asyncio.run(svc.add_item(title="Made in process", is_task=True))
    history = client.get(f"/api/v1/changes?item_id={item.id}", headers=H).json()["items"]
    assert [c["actor_kind"] for c in history] == ["person"]  # an unkeyed write is the owner's
    asyncio.run(svc.archive_item(item.id))
    asyncio.run(purge_items(svc, [str(item.id)]))
    events = client.get("/api/v1/changes", headers=H).json()["items"]
    purged = [e for e in events if e["op"] == "purge_item"]
    assert purged and all(e["actor_kind"] == "system" for e in purged)


@pytest.mark.parametrize("who", ["person", "agent"])
def test_the_item_page_says_what_kind_of_actor_changed_it_last(setup, who: str) -> None:
    client, _svc, tokens = setup
    item_id = _write(client, tokens[who], "Last change")
    for path in (f"/api/v1/items/{item_id}", f"/api/ui/items/{item_id}/view"):
        assert client.get(path, headers=H).json()["last_changed"]["actor_kind"] == who


def test_the_item_page_labels_a_person_as_you_not_by_key_name() -> None:
    from pathlib import Path

    js = (Path(__file__).resolve().parents[2] / "src/notesmcp/web/static/item.js").read_text(
        "utf-8"
    )
    assert '{ person: "you", system: "NotesMCP" }[v.last_changed.actor_kind]' in js


def test_find_items_names_the_agent_behind_each_item_only_an_agent_made(setup) -> None:
    client, _svc, tokens = setup
    theirs = _write(client, tokens["agent"], "Theirs")
    mine = _write(client, tokens["person"], "Mine")
    by_ids = client.get(
        f"/api/v1/queries/find-items?ids={theirs}&ids={mine}&with_made_by=true", headers=H
    ).json()
    assert by_ids["made_by"] == {theirs: "claude-laptop"}
    listed = client.get("/api/v1/queries/find-items?with_made_by=true", headers=H).json()
    assert listed["made_by"] == {theirs: "claude-laptop"}
    assert "made_by" not in client.get("/api/v1/queries/find-items", headers=H).json()
