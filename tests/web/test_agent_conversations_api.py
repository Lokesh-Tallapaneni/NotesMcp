"""Groups, new conversations, the Agents and Groups pages, usage and the conversation limits."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import quote

import pytest

from notesmcp.agent_sessions.usage import Reading
from tests.web.test_agent_chats_api import GROUPS, MASTER, H, Server

V1 = "/api/v1"
UIV = "/api/ui"


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", MASTER)
    s = Server()
    yield s
    s.run(s.cache.close())


def _group(server: Server, name: str, members: list[str], mode: str = "auto") -> str:
    r = server.client.post(GROUPS, json={"name": name, "members": members, "mode": mode}, headers=H)
    assert r.status_code == 201, r.text
    return str(r.json()["group"]["id"])


def test_a_new_group_opens_its_first_conversation_and_lists_it(server: Server) -> None:
    server.agent("nmcp_amy", "Builder", managed=True)
    server.agent("nmcp_bo", "Planner", managed=True)
    made = server.client.post(
        GROUPS, json={"name": "Team", "members": ["nmcp_amy", "nmcp_bo"]}, headers=H
    )
    where = "/api/v1/agent-groups/" + quote(made.json()["group"]["id"], safe="")
    assert made.headers["Location"] == where
    group, chat = made.json()["group"], made.json()["chat"]
    assert (group["name"], group["mode"], group["members"]) == (
        "Team",
        "approve",
        ["nmcp_amy", "nmcp_bo"],
    )
    assert (chat["title"], chat["kind"], chat["mode"]) == ("Team", "group", "approve")
    assert chat["group_id"] == group["id"]
    groups = server.client.get(f"{UIV}/agent-groups/view", headers=H).json()
    [row] = groups["groups"]
    assert (row["id"], row["name"], row["conversations"]) == (chat["group_id"], "Team", 1)
    assert [m["name"] for m in row["members"]] == ["Builder", "Planner"]


def test_a_group_conversation_starts_beside_the_first_with_the_same_members(
    server: Server,
) -> None:
    server.agent("nmcp_amy", "Builder", managed=True)
    group = _group(server, "Team", ["nmcp_amy"])
    r = server.client.post(f"{GROUPS}/{group}/conversations", json={"title": "Release"}, headers=H)
    assert r.status_code == 201, r.text
    new = r.json()["chat"]
    assert (new["title"], new["group_id"], new["mode"]) == ("Release", group, "auto")
    page = server.client.get(f"{UIV}/agent-groups/{group}/view", headers=H).json()
    assert sorted(c["chat"]["title"] for c in page["conversations"]) == ["Release", "Team"]


def test_changing_a_groups_members_and_mode_reaches_every_conversation(server: Server) -> None:
    server.agent("nmcp_amy", "Builder", managed=True)
    server.agent("nmcp_bo", "Planner", managed=True)
    group = _group(server, "Team", ["nmcp_amy"])
    server.client.post(f"{GROUPS}/{group}/conversations", json={}, headers=H)
    r = server.client.patch(
        f"{GROUPS}/{group}",
        json={"members": ["nmcp_amy", "nmcp_bo"], "mode": "approve"},
        headers=H,
    )
    assert r.json()["members"] == ["nmcp_amy", "nmcp_bo"]
    page = server.client.get(f"{UIV}/agent-groups/{group}/view", headers=H).json()
    for row in page["conversations"]:
        assert [m["prefix"] for m in row["chat"]["members"]] == ["nmcp_amy", "nmcp_bo"]
        assert row["chat"]["mode"] == "approve"


def test_an_archived_group_moves_to_archived_and_refuses_new_conversations(
    server: Server,
) -> None:
    server.agent("nmcp_amy", "Builder", managed=True)
    group = _group(server, "Old", ["nmcp_amy"])
    server.client.patch(f"{GROUPS}/{group}", json={"archived": True}, headers=H)
    view = server.client.get(f"{UIV}/agent-groups/view", headers=H).json()
    assert ([g["id"] for g in view["groups"]], [g["id"] for g in view["archived"]]) == (
        [],
        [group],
    )
    refused = server.client.post(f"{GROUPS}/{group}/conversations", json={}, headers=H)
    assert (refused.status_code, refused.json()["details"]["field"]) == (422, "group")


def test_a_new_agent_conversation_is_fresh_and_takes_the_owners_next_message(
    server: Server,
) -> None:
    agent = server.agent("nmcp_plan", "Planner", managed=True)
    server.post("direct:nmcp_plan", "first")
    r = server.client.post(f"{V1}/agents/{agent}/conversations", json={"title": "Taxes"}, headers=H)
    assert r.status_code == 201, r.text
    new = r.json()["chat"]
    assert (new["title"], new["kind"], r.json()["fresh"]) == ("Taxes", "direct", [])
    assert server.run(server.cache.agents.get_chat_session(agent, new["id"])) is None
    page = server.client.get(f"{UIV}/agents/{agent}/view", headers=H).json()
    assert page["conversations"][0]["chat"]["title"] == "Taxes"
    assert len(page["conversations"]) == 2


def test_remembering_copies_the_agents_latest_session(server: Server) -> None:
    agent = server.agent("nmcp_plan", "Planner", managed=True)
    now = datetime.now(UTC).isoformat()
    server.run(server.cache.agents.ensure_direct_chat("nmcp_plan", now=now))
    server.run(server.cache.agents.save_chat_session(agent, "direct:nmcp_plan", "sess-1", now=now))
    r = server.client.post(
        f"{V1}/agents/{agent}/conversations", json={"start": "remember"}, headers=H
    )
    assert r.status_code == 201, r.text
    saved = server.run(server.cache.agents.get_chat_session(agent, r.json()["chat"]["id"]))
    assert (saved.session_ref, saved.fork) == ("sess-1", True)


def test_remembering_needs_an_earlier_session(server: Server) -> None:
    agent = server.agent("nmcp_plan", "Planner", managed=True)
    r = server.client.post(
        f"{V1}/agents/{agent}/conversations", json={"start": "remember"}, headers=H
    )
    assert (r.status_code, r.json()["details"]["field"]) == (422, "start")
    assert "no earlier conversation" in r.json()["details"]["reason"]


def test_a_runtime_that_cannot_copy_a_session_cannot_remember(server: Server) -> None:
    agent = server.agent("nmcp_plan", "Planner", managed=True)
    server.run(server.cache.agents.update_managed_agent(agent, runtime="hermes"))
    page = server.client.get(f"{UIV}/agents/{agent}/view", headers=H).json()
    assert page["agent"]["can_remember"] is False
    r = server.client.post(
        f"{V1}/agents/{agent}/conversations", json={"start": "remember"}, headers=H
    )
    assert r.status_code == 422
    assert "cannot carry" in r.json()["details"]["reason"]


def test_the_agents_view_counts_conversations_and_sums_usage(server: Server) -> None:
    agent = server.agent("nmcp_plan", "Planner", managed=True)
    server.post("direct:nmcp_plan", "hi")
    server.sup.readings = {
        agent: {"direct:nmcp_plan": Reading(cpu_percent=12.5, memory_bytes=2048, processes=3)}
    }
    view = server.client.get(f"{UIV}/agents/view", headers=H).json()
    [row] = view["agents"]
    assert (row["agent"]["name"], row["conversations"], row["running"]) == ("Planner", 1, 1)
    assert row["usage"] == {"cpu_percent": 12.5, "memory_bytes": 2048}
    assert view["usage"] == {"cpu_percent": 12.5, "memory_bytes": 2048}
    assert view["limits"] == {"idle_minutes": 15, "at_once": 3}
    page = server.client.get(f"{UIV}/agents/{agent}/view", headers=H).json()
    [conv] = page["conversations"]
    assert (conv["running"], conv["usage"]["memory_bytes"]) == (True, 2048)
    usage = server.client.get(f"{V1}/agents/usage", headers=H).json()
    assert usage["agents"][0]["conversations"][0]["chat"] == "direct:nmcp_plan"


def test_the_conversation_limits_change_and_wake_the_agents(server: Server) -> None:
    r = server.client.patch(
        f"{V1}/agents/limits", json={"at_once": 5, "idle_minutes": 30}, headers=H
    )
    assert r.json() == {"idle_minutes": 30, "at_once": 5}
    assert server.sup.woken == 1
    got = server.client.get(f"{V1}/agents/limits", headers=H).json()
    assert got == {"idle_minutes": 30, "at_once": 5}
    refused = server.client.patch(f"{V1}/agents/limits", json={"at_once": 0}, headers=H)
    assert (refused.status_code, refused.json()["details"]["field"]) == (422, "at_once")


def test_a_conversation_with_one_agent_can_be_renamed(server: Server) -> None:
    agent = server.agent("nmcp_plan", "Planner", managed=True)
    new = server.client.post(f"{V1}/agents/{agent}/conversations", json={}, headers=H)
    chat = new.json()["chat"]["id"]
    r = server.client.patch(f"{V1}/agent-chats/{chat}", json={"name": "Budget"}, headers=H)
    assert r.json()["title"] == "Budget"


def _conversations(server: Server, agent: str, count: int) -> None:
    for n in range(count):
        r = server.client.post(
            f"{V1}/agents/{agent}/conversations", json={"title": f"C{n}"}, headers=H
        )
        assert r.status_code == 201, r.text


def test_an_agents_page_and_count_hold_every_conversation_past_the_list_cap(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.services import agent_chat_views

    agent = server.agent("nmcp_plan", "Planner", managed=True)
    server.post("direct:nmcp_plan", "first")
    _conversations(server, agent, 3)
    monkeypatch.setattr(agent_chat_views, "MAX_CHATS", 2)
    page = server.client.get(f"{UIV}/agents/{agent}/view", headers=H).json()
    assert len(page["conversations"]) == 4
    [row] = server.client.get(f"{UIV}/agents/view", headers=H).json()["agents"]
    assert row["conversations"] == 4


def test_a_groups_page_and_count_hold_every_conversation_past_the_list_cap(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.services import agent_chat_views

    server.agent("nmcp_a", "A", managed=True)
    server.agent("nmcp_b", "B", managed=True)
    group = _group(server, "Pair", ["nmcp_a", "nmcp_b"])
    for _ in range(2):
        r = server.client.post(f"{V1}/agent-groups/{group}/conversations", json={}, headers=H)
        assert r.status_code == 201, r.text
    monkeypatch.setattr(agent_chat_views, "MAX_CHATS", 1)
    page = server.client.get(f"{UIV}/agent-groups/{group}/view", headers=H).json()
    assert len(page["conversations"]) == 3
    [row] = server.client.get(f"{UIV}/agent-groups/view", headers=H).json()["groups"]
    assert row["conversations"] == 3


def test_the_chat_list_pages_through_every_chat_once(server: Server) -> None:
    agent = server.agent("nmcp_plan", "Planner", managed=True)
    server.post("direct:nmcp_plan", "first")
    _conversations(server, agent, 4)
    seen: list[str] = []
    cursor = None
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        body = server.client.get(f"{V1}/agent-chats", params=params, headers=H).json()
        assert len(body["items"]) <= 2
        seen += [c["id"] for c in body["items"]]
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 5


def test_a_deleted_agent_is_not_copied_into_its_groups_next_conversation(server: Server) -> None:
    server.agent("nmcp_amy", "Builder", managed=True)
    server.agent("nmcp_bo", "Planner", managed=True)
    group = _group(server, "Team", ["nmcp_amy", "nmcp_bo"])
    server.run(server.cache.agents.remove_chat_member("nmcp_bo"))
    assert server.run(server.cache.agents.get_agent_group(group)).members == ("nmcp_amy",)
    r = server.client.post(f"{GROUPS}/{group}/conversations", json={}, headers=H)
    assert r.status_code == 201, r.text
    members = server.run(server.cache.agents.list_chat_members(r.json()["chat"]["id"]))
    assert [m.prefix for m in members] == ["nmcp_amy"]


def test_the_agents_page_names_the_conversation_remembering_copies(server: Server) -> None:
    agent = server.agent("nmcp_plan", "Planner", managed=True)
    now = datetime.now(UTC).isoformat()
    taxes = server.client.post(
        f"{V1}/agents/{agent}/conversations", json={"title": "Taxes"}, headers=H
    ).json()["chat"]["id"]
    server.run(server.cache.agents.save_chat_session(agent, taxes, "sess-1", now=now))
    server.client.post(f"{V1}/agents/{agent}/conversations", json={"title": "Budget"}, headers=H)
    page = server.client.get(f"{UIV}/agents/{agent}/view", headers=H).json()
    assert page["conversations"][0]["title"] == "Budget"
    assert page["remember_from"] == "Taxes"
    server.client.patch(f"{V1}/agent-chats/{taxes}", json={"archived": True}, headers=H)
    page = server.client.get(f"{UIV}/agents/{agent}/view", headers=H).json()
    assert page["remember_from"] == "Taxes"


def test_an_agent_without_a_saved_session_has_nothing_to_remember(server: Server) -> None:
    agent = server.agent("nmcp_plan", "Planner", managed=True)
    server.client.post(f"{V1}/agents/{agent}/conversations", json={"title": "Taxes"}, headers=H)
    page = server.client.get(f"{UIV}/agents/{agent}/view", headers=H).json()
    assert page["remember_from"] is None
