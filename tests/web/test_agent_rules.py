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
from tests.web.conftest import client, tag_id  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")


def _rules(client: TestClient) -> dict[str, bool]:  # noqa: F811
    body = client.get("/api/v1/agent-rules", headers=H).json()
    return {r["rule"]: r["enabled"] for r in body["rules"]}


def _set(client: TestClient, rule: str, enabled: bool) -> None:  # noqa: F811
    r = client.patch(f"/api/v1/agent-rules/{rule}", json={"enabled": enabled}, headers=H)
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
        "accept_agent_changes": False,
    }
    _set(client, "hold_deletes", True)
    assert _rules(client)["hold_deletes"] is True


def test_an_unknown_rule_is_rejected(client: TestClient) -> None:  # noqa: F811
    r = client.patch("/api/v1/agent-rules/nonsense", json={"enabled": True}, headers=H)
    assert r.status_code == 404 and "hold_deletes" in r.text


def test_only_an_admin_can_change_the_rules(client: TestClient) -> None:  # noqa: F811
    token = asyncio.run(
        ak.mint(client.app.state.service.cache, label="writer", scope="write")
    ).token
    r = client.patch(
        "/api/v1/agent-rules/hold_deletes",
        json={"enabled": True},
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
    events = client.get("/api/v1/changes?limit=20", headers=H).json()["items"]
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
    project = client.post("/api/v1/projects", json={"name": "P"}, headers=H).json()["id"]
    _set(client, "hold_deletes", True)
    assert _held(client, svc.delete_tag(tag_id(client, "old", H))) == "hold_deletes"
    assert _held(client, svc.archive_project(project)) == "hold_deletes"
    tags = {t["name"] for t in client.get("/api/v1/tags", headers=H).json()["items"]}
    assert "old" in tags


def test_tag_delete_and_project_archive_pass_with_the_rule_off(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    client.post("/api/v1/items", json={"title": "t", "tags": ["old"]}, headers=H)
    project = client.post("/api/v1/projects", json={"name": "P"}, headers=H).json()["id"]
    assert _held(client, svc.delete_tag(tag_id(client, "old", H))) is None
    assert _held(client, svc.archive_project(project)) is None


def _agent_token(client: TestClient, scope: str = "write") -> str:  # noqa: F811
    cache = client.app.state.service.cache
    return asyncio.run(ak.mint(cache, label="claude", scope=scope, kind="agent")).token


def _pending(client: TestClient) -> int:  # noqa: F811
    return asyncio.run(client.app.state.service.cache.count_unreviewed_changes())


def test_an_agents_changes_wait_for_review_until_the_owner_lets_them_through(
    client: TestClient,  # noqa: F811
) -> None:
    """Every agent edit waited in Review; there was no way to keep an agent's work as it goes."""
    item = client.post("/api/v1/items", json={"title": "Draft"}, headers=H).json()["id"]
    agent = {**H, "Authorization": f"Bearer {_agent_token(client)}"}
    assert (
        client.patch(f"/api/v1/items/{item}", json={"title": "Draft 2"}, headers=agent).status_code
        == 200
    )
    assert _pending(client) == 1
    _set(client, "accept_agent_changes", True)
    assert (
        client.patch(f"/api/v1/items/{item}", json={"title": "Draft 3"}, headers=agent).status_code
        == 200
    )
    assert (
        client.patch(f"/api/v1/items/{item}", json={"body": "more"}, headers=agent).status_code
        == 200
    )
    assert _pending(client) == 1  # only the change made before the rule
    history = client.get(f"/api/v1/changes?item_id={item}&limit=20", headers=H).json()["items"]
    kept = [e for e in history if e["actor"] == "claude" and e["op"] == "update_item"]
    assert len(kept) == 3  # still in History, with who made them


def test_a_hold_rule_still_refuses_what_auto_accept_would_keep(
    client: TestClient,  # noqa: F811
) -> None:
    item = client.post("/api/v1/items", json={"title": "Keep", "is_task": True}, headers=H).json()
    _set(client, "accept_agent_changes", True)
    _set(client, "hold_deletes", True)
    agent = {**H, "Authorization": f"Bearer {_agent_token(client)}"}
    r = client.patch(f"/api/v1/items/{item['id']}", json={"archived": True}, headers=agent)
    assert r.status_code == 403 and "held by your rule" in r.text


def test_an_agent_key_cannot_switch_the_rules_even_with_admin(
    client: TestClient,  # noqa: F811
) -> None:
    """An agent with an admin key could let its own changes skip review."""
    agent = {**H, "Authorization": f"Bearer {_agent_token(client, 'admin')}"}
    r = client.patch(
        "/api/v1/agent-rules/accept_agent_changes", json={"enabled": True}, headers=agent
    )
    assert r.status_code == 403
    assert _rules(client)["accept_agent_changes"] is False


def test_an_auto_accepted_change_never_rewrites_a_change_already_reviewed(
    client: TestClient,  # noqa: F811
) -> None:
    """The request id is the client's own (X-Request-ID): a later call reusing it folded into
    the row a person had accepted, rewriting it and hiding the new change from webhooks."""
    item = client.post("/api/v1/items", json={"title": "A"}, headers=H).json()["id"]
    agent = {**H, "Authorization": f"Bearer {_agent_token(client)}", "X-Request-ID": "repeat"}
    assert (
        client.patch(f"/api/v1/items/{item}", json={"title": "B"}, headers=agent).status_code == 200
    )
    first = client.get(f"/api/v1/changes?item_id={item}&limit=5", headers=H).json()["items"][0]
    assert client.post(f"/api/v1/changes/{first['id']}/accept", headers=H).status_code == 200
    _set(client, "accept_agent_changes", True)
    assert (
        client.patch(f"/api/v1/items/{item}", json={"title": "C"}, headers=agent).status_code == 200
    )
    rows = client.get(f"/api/v1/changes?item_id={item}&limit=5", headers=H).json()["items"]
    edits = [r for r in rows if r["op"] == "update_item"]
    assert len(edits) == 2  # the reviewed change kept as it was, the new one its own row
    reviewed = next(r for r in edits if r["id"] == first["id"])
    assert reviewed["diff"] == {"title": ["A", "B"]} and reviewed["review"] == "accepted"
    newer = next(r for r in edits if r["id"] != first["id"])
    assert newer["id"] > first["id"] and newer["diff"] == {"title": ["B", "C"]}


def test_a_pending_change_never_folds_across_a_newer_auto_accepted_one(
    client: TestClient,  # noqa: F811
) -> None:
    """A->B pending, B->C auto-accepted, rule off, C->D with the same request id: C->D folded
    into the first row as A->D, and reverting it overwrote the accepted C (CodeRabbit on #243)."""
    item = client.post("/api/v1/items", json={"title": "A"}, headers=H).json()["id"]
    agent = {**H, "Authorization": f"Bearer {_agent_token(client)}", "X-Request-ID": "same"}
    for title, auto in (("B", False), ("C", True), ("D", False)):
        _set(client, "accept_agent_changes", auto)
        r = client.patch(f"/api/v1/items/{item}", json={"title": title}, headers=agent)
        assert r.status_code == 200
    rows = client.get(f"/api/v1/changes?item_id={item}&limit=10", headers=H).json()["items"]
    diffs = sorted((r["id"], r["diff"]["title"]) for r in rows if r["op"] == "update_item")
    assert [d for _, d in diffs] == [["A", "B"], ["B", "C"], ["C", "D"]]


def _edit(client: TestClient, item: str, agent: dict[str, str], title: str) -> int:  # noqa: F811
    assert (
        client.patch(f"/api/v1/items/{item}", json={"title": title}, headers=agent).status_code
        == 200
    )
    rows = client.get(f"/api/v1/changes?item_id={item}&limit=1", headers=H).json()["items"]
    return int(rows[0]["id"])


def test_undo_never_overwrites_work_the_owner_keeps_automatically(
    client: TestClient,  # noqa: F811
) -> None:
    """A->B pending, then B->C and C->B kept by the rule: Undo of A->B saw B and put back A,
    losing the kept work (CodeRabbit on #243). It is refused while later kept work exists."""
    item = client.post("/api/v1/items", json={"title": "A"}, headers=H).json()["id"]
    agent = {**H, "Authorization": f"Bearer {_agent_token(client)}"}
    pending = _edit(client, item, agent, "B")
    _set(client, "accept_agent_changes", True)
    _edit(client, item, agent, "C")
    _edit(client, item, agent, "B")
    r = client.post(f"/api/v1/changes/{pending}/revert", headers=H)
    assert r.status_code == 409 and "kept" in r.text
    assert client.get(f"/api/v1/items/{item}", headers=H).json()["item"]["title"] == "B"


def test_restore_never_reapplies_over_work_the_owner_keeps_automatically(
    client: TestClient,  # noqa: F811
) -> None:
    item = client.post("/api/v1/items", json={"title": "A"}, headers=H).json()["id"]
    agent = {**H, "Authorization": f"Bearer {_agent_token(client)}"}
    pending = _edit(client, item, agent, "B")
    assert client.post(f"/api/v1/changes/{pending}/revert", headers=H).status_code == 200
    _set(client, "accept_agent_changes", True)
    _edit(client, item, agent, "C")
    _edit(client, item, agent, "A")
    r = client.post(f"/api/v1/changes/{pending}/restore", headers=H)
    assert r.status_code == 409 and "kept" in r.text
    assert client.get(f"/api/v1/items/{item}", headers=H).json()["item"]["title"] == "A"


def test_pruning_keeps_kept_work_that_guards_an_older_pending_change(
    client: TestClient,  # noqa: F811
) -> None:
    """After 90 days pruning dropped the kept B->C row but kept the pending A->B one, so Undo
    lost its guard and could put back A over kept work (CodeRabbit on #243)."""
    from datetime import UTC, datetime, timedelta

    item = client.post("/api/v1/items", json={"title": "A"}, headers=H).json()["id"]
    agent = {**H, "Authorization": f"Bearer {_agent_token(client)}"}
    pending = _edit(client, item, agent, "B")
    _set(client, "accept_agent_changes", True)
    _edit(client, item, agent, "C")
    _edit(client, item, agent, "B")
    later = datetime.now(UTC) + timedelta(days=120)
    asyncio.run(client.app.state.service.cache.prune_change_log(now=later))
    r = client.post(f"/api/v1/changes/{pending}/revert", headers=H)
    assert r.status_code == 409 and "kept" in r.text
