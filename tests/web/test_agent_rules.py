"""Agent rules: what API-key callers may change, and that humans are never held."""

from __future__ import annotations

import asyncio
import contextlib

from veloce import TestClient

from notesmcp.aggregator.agent_rules import guard
from notesmcp.core.errors import HeldByRuleError
from notesmcp.core.ids import ItemId
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import Actor, acting_as
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")


def _rules(client: TestClient) -> dict[str, bool]:  # noqa: F811
    body = client.get("/api/v1/agents/rules", headers=H).json()
    return {r["rule"]: r["enabled"] for r in body["rules"]}


def _set(client: TestClient, rule: str, enabled: bool) -> None:  # noqa: F811
    r = client.post("/api/v1/agents/rules", json={"rule": rule, "enabled": enabled}, headers=H)
    assert r.status_code == 200


def _as_agent(client: TestClient, coro):  # noqa: F811
    async def run():
        with acting_as(AGENT):
            return await coro

    return asyncio.run(run())


def test_the_rules_have_defaults_and_can_be_switched(client: TestClient) -> None:  # noqa: F811
    assert _rules(client) == {
        "hold_synced_edits": True,
        "hold_deletes": False,
        "agents_create_notes": True,
    }
    _set(client, "hold_deletes", True)
    assert _rules(client)["hold_deletes"] is True


def test_an_unknown_rule_is_rejected(client: TestClient) -> None:  # noqa: F811
    r = client.post("/api/v1/agents/rules", json={"rule": "nonsense", "enabled": True}, headers=H)
    assert r.status_code in {400, 422} and "unknown rule" in r.text


def test_only_an_admin_can_change_the_rules(client: TestClient) -> None:  # noqa: F811
    token = asyncio.run(
        ak.mint(client.app.state.service.cache, label="writer", scope="write")
    ).token
    r = client.post(
        "/api/v1/agents/rules",
        json={"rule": "hold_deletes", "enabled": True},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403 and _rules(client)["hold_deletes"] is False


def test_with_hold_deletes_on_an_agent_cannot_archive_but_you_can(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    item = client.post("/api/v1/items", json={"title": "Keep", "is_task": True}, headers=H).json()[
        "id"
    ]
    _set(client, "hold_deletes", True)
    try:
        _as_agent(client, svc.archive_item(ItemId(item)))
    except HeldByRuleError as exc:
        assert exc.rule == "hold_deletes"
    else:
        raise AssertionError("the agent's archive should have been held")
    assert (
        client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=H).status_code == 200
    )


def test_a_held_change_is_logged_in_activity(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    item = client.post("/api/v1/items", json={"title": "Keep", "is_task": True}, headers=H).json()[
        "id"
    ]
    _set(client, "hold_deletes", True)
    with contextlib.suppress(HeldByRuleError):
        _as_agent(client, svc.archive_item(ItemId(item)))
    events = client.get("/api/v1/activity/feed?limit=20", headers=H).json()["events"]
    assert any(
        e["op"] == "refused:archive_item:rule" and e["actor"] == "claude-desktop" for e in events
    )


def test_with_the_rule_off_the_agent_can_archive(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    item = client.post("/api/v1/items", json={"title": "Fine", "is_task": True}, headers=H).json()[
        "id"
    ]
    _as_agent(client, svc.archive_item(ItemId(item)))
    assert client.get(f"/api/v1/items/{item}", headers=H).json()["item"]["archived"] is True


def test_agents_can_create_notes_until_the_rule_is_turned_off(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    _as_agent(client, svc.add_item(title="Note one", is_task=False))
    _set(client, "agents_create_notes", False)
    try:
        _as_agent(client, svc.add_item(title="Note two", is_task=False))
    except HeldByRuleError as exc:
        assert exc.rule == "agents_create_notes"
    else:
        raise AssertionError("the note should have been held")
    _as_agent(client, svc.add_item(title="A task", is_task=True))
    titles = {
        i["title"] for i in client.get("/api/v1/queries/find-items", headers=H).json()["items"]
    }
    assert "Note two" not in titles and "A task" in titles


def test_hold_synced_edits_holds_agents_on_synced_items_only(client: TestClient) -> None:  # noqa: F811
    cache = client.app.state.service.cache
    _set(client, "hold_synced_edits", True)

    async def attempt(*, synced: bool, actor: Actor | None) -> bool:
        with acting_as(actor):
            try:
                await guard(cache, "mark_done", item_id="x", synced=synced, is_note=False)
            except HeldByRuleError:
                return True
            return False

    assert asyncio.run(attempt(synced=True, actor=AGENT)) is True
    assert asyncio.run(attempt(synced=False, actor=AGENT)) is False
    assert (
        asyncio.run(attempt(synced=True, actor=Actor("local", "local", "admin", kind="person")))
        is False
    )
    assert asyncio.run(attempt(synced=True, actor=None)) is False
    phone = Actor(prefix="nmk_phone", label="my-phone", scope="write", kind="person")
    assert asyncio.run(attempt(synced=True, actor=phone)) is False
    _set(client, "hold_synced_edits", False)
    assert asyncio.run(attempt(synced=True, actor=AGENT)) is False


def _synced_item(client: TestClient) -> str:  # noqa: F811
    cache = client.app.state.service.cache
    asyncio.run(
        cache.upsert_item(
            id="gh-1",
            source="github",
            external_id="acme/web#1",
            title="Synced issue",
            body="",
            is_task=True,
            done=False,
            done_at=None,
            due_at=None,
            snoozed_until=None,
            project_id=None,
            assigned_to_me=False,
            archived=False,
        )
    )
    return "gh-1"


def _held(client: TestClient, coro) -> str | None:  # noqa: F811
    try:
        _as_agent(client, coro)
    except HeldByRuleError as exc:
        return exc.rule
    except Exception as exc:
        return type(exc).__name__
    return None


def test_hold_synced_edits_also_holds_remote_only_writes(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    item = ItemId(_synced_item(client))
    _set(client, "hold_synced_edits", True)
    assert _held(client, svc.add_comment(item, "hi")) == "hold_synced_edits"
    assert _held(client, svc.set_remote_status(item, "closed")) == "hold_synced_edits"
    assert _held(client, svc.add_remote_label(item, "bug")) == "hold_synced_edits"
    assert _held(client, svc.remove_remote_label(item, "bug")) == "hold_synced_edits"


def test_remote_only_writes_reach_the_provider_when_the_rule_is_off(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    _set(client, "hold_synced_edits", False)
    item = ItemId(_synced_item(client))
    # No github source is configured here, so reaching the provider ends in read_only.
    assert _held(client, svc.add_comment(item, "hi")) == "ReadOnlyError"
    assert _held(client, svc.set_remote_status(item, "closed")) == "ReadOnlyError"


def test_hold_deletes_covers_tag_delete_and_project_archive(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    client.post("/api/v1/items", json={"title": "t", "tags": ["old"]}, headers=H)
    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "P"}, headers=H
    ).json()["id"]
    _set(client, "hold_deletes", True)
    assert _held(client, svc.manage_tag("delete", "old")) == "hold_deletes"
    assert _held(client, svc.archive_project(project)) == "hold_deletes"
    tags = {t["name"] for t in client.post("/api/v1/tags/list", json={}, headers=H).json()["tags"]}
    assert "old" in tags


def test_tag_delete_and_project_archive_pass_with_the_rule_off(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    client.post("/api/v1/items", json={"title": "t", "tags": ["old"]}, headers=H)
    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "P"}, headers=H
    ).json()["id"]
    assert _held(client, svc.manage_tag("delete", "old")) is None
    assert _held(client, svc.archive_project(project)) is None
