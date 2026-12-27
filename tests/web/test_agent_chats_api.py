"""The agent chat routes: posting, the chat view with statuses and progress, approvals, the list.

The managed loop is not running here (a fake supervisor answers ``current_progress``); turns are
written straight to the cache where a status needs one.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.agent_sessions.progress import ProgressView
from notesmcp.agent_sessions.usage import Reading
from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.security import api_keys as ak
from notesmcp.security.public_listener import mark_remote
from notesmcp.web import state as app_state
from notesmcp.web.app import create_app
from tests.mcp_server._helpers import list_tool_names, make_server, make_service
from tests.web.conftest import _build_aggregator, sign_in

P = "/api/v1/agent-chats"
UI = "/api/ui/agent-chats"
GROUPS = "/api/v1/agent-groups"
H = {"X-Requested-With": "NotesMCP"}
LOCAL = messaging.LOOPBACK_PREFIX


class FakeSupervisor:
    pair_limit = 20
    runs_agents = True

    def __init__(self) -> None:
        self.progress: dict[str, ProgressView] = {}
        self.resumed: list[str] = []
        # (chat, ask id) of the tool calls waiting for the person, and what each was answered.
        self.asks: set[tuple[str, str]] = set()
        self.answered: list[tuple[str, str, bool]] = []
        self.started: list[str] = []
        # Readings of running conversations, by agent then chat.
        self.readings: dict[str, dict[str, Reading]] = {}
        self.woken = 0

    async def start_agent(self, agent_id: str) -> None:
        self.started.append(agent_id)

    def answer_ask(self, chat_id: str, ask_id: str, *, allow: bool) -> bool:
        if (chat_id, ask_id) not in self.asks:
            return False
        self.asks.discard((chat_id, ask_id))
        self.answered.append((chat_id, ask_id, allow))
        return True

    def current_progress(self, agent_id: str, chat_id: str | None = None) -> ProgressView | None:
        view = self.progress.get(agent_id)
        return view if view is not None and chat_id in (None, view.chat_id) else None

    def held_back(self, agent_id: str) -> frozenset[str]:
        return frozenset()

    def count_asks(self) -> int:
        return sum(1 for p in self.progress.values() if p.asking)

    def state_of(self, agent_id: str) -> str:
        return "idle"

    async def resume_chat(self, chat_id: str) -> None:
        self.resumed.append(chat_id)

    def usage(self) -> dict[str, dict[str, Reading]]:
        return self.readings

    def running_conversations(self, agent_id: str) -> list[tuple[str, object]]:
        return [(chat, None) for chat in self.readings.get(agent_id, {})]

    def wake_all(self) -> None:
        self.woken += 1


MASTER = "agent-chats-api-key"


class Server:
    def __init__(self) -> None:
        self.agg = asyncio.run(_build_aggregator(master_key=MASTER))
        self.app = create_app(service=self.agg)
        self.sup = FakeSupervisor()
        self.app.state.agent_supervisor = self.sup
        self.client = TestClient(self.app)
        # Managed agents exist in these tests, so this computer alone is not the person.
        sign_in(self.client, MASTER)

    @property
    def cache(self) -> Any:
        return self.agg.cache

    def run(self, coro: Any) -> Any:
        return asyncio.run(coro)

    def agent(
        self,
        prefix: str,
        name: str,
        *,
        managed: bool = False,
        state: str = "idle",
        workdir: str = ".",
    ) -> str:
        self.run(messaging.register(self.cache, prefix=prefix, display_name=name))
        if not managed:
            return prefix
        agent_id = f"id-{prefix}"
        self.run(
            self.cache.agents.add_managed_agent(
                agent_id=agent_id, name=name, runtime="claude", workdir=workdir,
                permission_mode="read-only", key_prefix=prefix, settings={},
            )
        )  # fmt: skip
        self.run(self.cache.agents.update_managed_agent(agent_id, state=state))
        return agent_id

    def post(self, chat_id: str, body: str, **extra: Any) -> dict[str, Any]:
        r = self.client.post(f"{P}/{chat_id}/posts", json={"body": body, **extra}, headers=H)
        assert r.status_code == 201, r.text
        return dict(r.json())

    def view(self, chat_id: str) -> dict[str, Any]:
        r = self.client.get(f"{UI}/{chat_id}/view", headers=H)
        assert r.status_code == 200, r.text
        return dict(r.json())

    @property
    def wake(self) -> WakeRegistry:
        wake = app_state.wake_registry(self.app)
        assert wake is not None
        return wake

    def held(self, sender: str, to: str, body: str = "ship it?") -> str:
        sent = self.run(
            messaging.send_post(
                self.cache, self.wake, from_prefix=sender, to_prefixes=[to], body=body
            )
        )
        assert sent.held == "approval"
        return str(sent.messages[0].id)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", MASTER)
    s = Server()
    yield s
    s.run(s.cache.close())


def test_post_and_view_round_trip(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True)
    posted = server.post("direct:nmcp_plan", "hello")
    assert (posted["author"], posted["mine"], posted["body"]) == ("You", True, "hello")
    assert [(r["name"], r["status"]) for r in posted["recipients"]] == [("Planner", "sent")]
    view = server.view("direct:nmcp_plan")
    assert view["chat"]["title"] == "Planner"
    assert view["chat"]["kind"] == "direct"
    assert [p["body"] for p in view["posts"]] == ["hello"]
    assert view["queued"] == [] and view["progress"] == [] and view["held"] == []


def test_posting_starts_the_stopped_agents_it_goes_to(server: Server) -> None:
    stopped = server.agent("nmcp_plan", "Planner", managed=True, state="stopped")
    server.run(server.cache.agents.update_managed_agent(stopped, enabled=False))
    server.agent("nmcp_build", "Builder", managed=True)
    group = server.client.post(
        GROUPS, json={"name": "Team", "members": ["nmcp_plan", "nmcp_build"]}, headers=H
    )
    assert group.status_code == 201, group.text
    server.post(group.json()["chat"]["id"], "Hii")
    assert server.sup.started == [stopped]


def test_a_post_carries_its_markdown_rendered_safely(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True)
    body = "**Done**\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n<script>x()</script>"
    posted = server.post("direct:nmcp_plan", body)
    html = server.view("direct:nmcp_plan")["posts"][0]["rendered_body"]
    assert posted["body"] == body
    assert "<strong>Done</strong>" in html and "<table>" in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert posted["rendered_body"] == html


def test_a_member_carries_its_folder_so_chats_can_be_told_apart(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True, workdir="C:/work/TestC")
    server.agent("nmcp_far", "Far")
    view = server.view("direct:nmcp_plan")["chat"]["members"]
    assert view[0]["workdir"] == "C:/work/TestC"
    assert server.view("direct:nmcp_far")["chat"]["members"][0]["workdir"] is None


def test_a_member_carries_what_it_says_it_does_beside_the_persons_role(server: Server) -> None:
    server.agent("nmcp_far", "Far")
    server.run(
        messaging.register(server.cache, prefix="nmcp_far", display_name="Far", about="Runs tests")
    )
    member = server.view("direct:nmcp_far")["chat"]["members"][0]
    assert (member["role"], member["about"]) == (None, "Runs tests")


def test_a_member_at_its_usage_limit_says_until_when(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True)
    at = "2026-12-14T14:30:00+00:00"
    server.run(server.cache.agents.update_managed_agent(agent_id, state="limited", resume_at=at))
    member = server.view("direct:nmcp_plan")["chat"]["members"][0]
    assert (member["state"], member["state_text"], member["resume_at"]) == (
        "limited",
        "Usage limit",
        at,
    )
    assert member["state_since"] is not None
    server.run(server.cache.agents.update_managed_agent(agent_id, state="idle"))
    assert server.view("direct:nmcp_plan")["chat"]["members"][0]["resume_at"] is None


def test_view_shows_progress_so_far_mid_turn(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True, state="working")
    server.post("direct:nmcp_plan", "go")
    server.sup.progress[agent_id] = ProgressView(
        agent_id=agent_id, turn_id="t1", chat_id="direct:nmcp_plan", text="Hel",
        thinking="hmm", steps=[{"id": "s1", "label": "Read a.py", "outcome": "running"}],
        more_steps=0, part=3,
    )  # fmt: skip
    progress = server.view("direct:nmcp_plan")["progress"]
    assert progress == [
        {
            "agent_id": agent_id, "turn_id": "t1", "chat_id": "direct:nmcp_plan", "text": "Hel",
            "thinking": "hmm", "steps": [{"id": "s1", "label": "Read a.py", "outcome": "running",
                                          "kind": "tool", "parent": ""}],
            "more_steps": 0, "part": 3, "html": "", "stable_lines": 0, "asking": None,
        }
    ]  # fmt: skip


def test_a_tool_call_waiting_for_you_shows_and_takes_your_answer(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True, state="working")
    server.post("direct:nmcp_plan", "go")
    asking = {
        "id": "k1",
        "label": "Run npm test",
        "detail": "npm test",
        "at": "2026-12-17T10:00:00+00:00",
    }
    server.sup.progress[agent_id] = ProgressView(
        agent_id=agent_id, turn_id="t1", chat_id="direct:nmcp_plan", text="", thinking="",
        steps=[], more_steps=0, part=1, asking=asking,
    )  # fmt: skip
    server.sup.asks.add(("direct:nmcp_plan", "k1"))
    assert server.view("direct:nmcp_plan")["progress"][0]["asking"] == asking
    # It needs you like a held message: on the chat's row in the list and in the Agents badge.
    row = server.client.get(f"{UI}/list", headers=H).json()["recent"][0]
    assert row["asking"] == {
        "id": "k1", "author": "Planner", "label": "Run npm test", "at": asking["at"],
    }  # fmt: skip
    assert server.client.get("/api/ui/nav/counts", headers=H).json()["agents"] == 1
    r = server.client.post(f"{P}/direct:nmcp_plan/asks/k1", json={"allow": False}, headers=H)
    assert r.status_code == 200 and r.json() == {"allow": False}
    assert server.sup.answered == [("direct:nmcp_plan", "k1", False)]
    # Answered, stopped or timed out: it no longer waits.
    r = server.client.post(f"{P}/direct:nmcp_plan/asks/k1", json={"allow": True}, headers=H)
    assert r.status_code == 409 and "no longer waiting" in r.text
    r = server.client.post(f"{P}/direct:nobody/asks/k1", json={"allow": True}, headers=H)
    assert r.status_code == 404
    r = server.client.post(f"{P}/direct:nmcp_plan/asks/k1", json={"allow": [1]}, headers=H)
    assert r.status_code == 422


def test_queued_strip_is_owner_rows_only_oldest_first(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True, state="working")
    first = server.post("direct:nmcp_plan", "first")
    server.run(
        server.cache.agents.add_agent_turn(
            agent_id, message_id=first["recipients"][0]["message_id"], peer=LOCAL, attempt=1
        )
    )
    second = server.post("direct:nmcp_plan", "second")
    third = server.post("direct:nmcp_plan", "third")
    view = server.view("direct:nmcp_plan")
    assert [q["id"] for q in view["queued"]] == [second["id"], third["id"]]
    assert [p["body"] for p in view["posts"]] == ["first"]
    assert view["posts"][0]["recipients"][0]["status"] == "read"
    assert second["recipients"][0]["status"] == "queued"


def test_queued_message_can_be_edited_then_removed(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True, state="working")
    first = server.post("direct:nmcp_plan", "first")
    server.run(
        server.cache.agents.add_agent_turn(
            agent_id, message_id=first["recipients"][0]["message_id"], peer=LOCAL, attempt=1
        )
    )
    queued = server.post("direct:nmcp_plan", "draft")["recipients"][0]["message_id"]
    r = server.client.patch(f"{P}/messages/{queued}", json={"body": "better"}, headers=H)
    assert r.status_code == 200, r.text
    assert [q["body"] for q in server.view("direct:nmcp_plan")["queued"]] == ["better"]
    assert server.client.delete(f"{P}/messages/{queued}", headers=H).status_code == 204
    assert server.view("direct:nmcp_plan")["queued"] == []
    taken = first["recipients"][0]["message_id"]
    late = server.client.patch(f"{P}/messages/{taken}", json={"body": "x"}, headers=H)
    assert late.status_code == 409


def test_approve_route_releases_and_wakes(server: Server) -> None:
    server.agent("nmcp_amy", "Builder")
    server.agent("nmcp_zed", "Reviewer")
    held = server.held("nmcp_amy", "nmcp_zed")
    chat = "pair:nmcp_amy:nmcp_zed"
    assert server.view(chat)["held"] == [held]
    r = server.client.post(f"{P}/messages/approve", json={"ids": [held]}, headers=H)
    assert r.status_code == 200, r.text
    inbox = server.run(
        messaging.recv(server.cache, server.wake, recipient_prefix="nmcp_zed", limit=10)
    )
    assert [m.id for m in inbox] == [held]
    assert server.view(chat)["held"] == []
    again = server.client.post(f"{P}/messages/approve", json={"ids": [held]}, headers=H)
    assert again.status_code == 409


def test_decline_and_send_edited_routes(server: Server) -> None:
    server.agent("nmcp_amy", "Builder")
    server.agent("nmcp_zed", "Reviewer")
    one = server.held("nmcp_amy", "nmcp_zed")
    two = server.held("nmcp_amy", "nmcp_zed", "ship it today?")
    assert server.client.post(f"{P}/messages/{one}/decline", headers=H).status_code == 200
    r = server.client.post(f"{P}/messages/{two}/send-edited", json={"body": "ok"}, headers=H)
    assert r.status_code == 200, r.text
    posts = server.view("pair:nmcp_amy:nmcp_zed")["posts"]
    by_id = {p["recipients"][0]["message_id"]: p for p in posts if p["recipients"]}
    assert by_id[one]["held"] == "declined"
    assert (by_id[two]["body"], by_id[two]["edited_by"]) == ("ok", "person")
    notice = [p for p in posts if p["notice"]]
    assert [p["body"] for p in notice] == ["The person did not send your message to Reviewer."]


def test_mode_switch_and_resume(server: Server) -> None:
    server.agent("nmcp_amy", "Builder")
    server.agent("nmcp_zed", "Reviewer")
    held = server.held("nmcp_amy", "nmcp_zed")
    chat = "pair:nmcp_amy:nmcp_zed"
    r = server.client.patch(f"{P}/{chat}", json={"mode": "auto", "send_waiting": True}, headers=H)
    assert r.status_code == 200, r.text
    assert (r.json()["mode"], r.json()["waiting"]) == ("auto", 0)
    assert server.view(chat)["held"] == [] and held
    resumed = server.client.patch(f"{P}/{chat}", json={"paused": False}, headers=H)
    assert resumed.status_code == 200
    assert server.sup.resumed == [chat]
    direct = server.client.patch(f"{P}/direct:nmcp_amy", json={"mode": "approve"}, headers=H)
    assert direct.status_code == 422


def test_pause_by_you_holds_the_chat_and_says_so(server: Server) -> None:
    server.agent("nmcp_amy", "Builder")
    server.agent("nmcp_zed", "Reviewer")
    launch = {"name": "Launch", "members": ["nmcp_amy", "nmcp_zed"], "mode": "auto"}
    made = server.client.post(GROUPS, json=launch, headers=H)
    chat = made.json()["chat"]["id"]
    r = server.client.patch(f"{P}/{chat}", json={"paused": True}, headers=H)
    assert r.status_code == 200, r.text
    assert (r.json()["paused"], r.json()["paused_by_you"]) == (True, True)
    # Writing in it keeps your pause, unlike a pause by the reply limit.
    posted = server.post(chat, "@Reviewer look")
    assert [(x["status"], x["reason"]) for x in posted["recipients"]] == [
        ("waiting", "Paused by you")
    ]
    assert server.view(chat)["chat"]["paused_by_you"] is True
    server.post("direct:nmcp_amy", "hi")
    direct = server.client.patch(f"{P}/direct:nmcp_amy", json={"paused": True}, headers=H)
    assert direct.status_code == 422
    unknown = server.client.patch(f"{P}/group:nope", json={"paused": True}, headers=H)
    assert unknown.status_code == 404


def test_group_chat_create_and_post_to_a_tagged_member(server: Server) -> None:
    server.agent("nmcp_amy", "Builder")
    server.agent("nmcp_zed", "Reviewer")
    r = server.client.post(
        GROUPS, json={"name": "Launch", "members": ["nmcp_amy", "nmcp_zed"]}, headers=H
    )
    assert r.status_code == 201, r.text
    chat = r.json()["chat"]
    assert (chat["kind"], chat["mode"], chat["title"]) == ("group", "approve", "Launch")
    posted = server.post(chat["id"], "@Reviewer look")
    assert [x["prefix"] for x in posted["recipients"]] == ["nmcp_zed"]
    assert posted["mentions"] == ["nmcp_zed"] and posted["mentions_all"] is False


def test_badge_counts_held_messages_only(server: Server) -> None:
    server.agent("nmcp_amy", "Builder")
    server.agent("nmcp_zed", "Reviewer", managed=True)
    server.post("direct:nmcp_zed", "not a held one")
    held = server.held("nmcp_amy", "nmcp_zed")
    assert server.client.get("/api/ui/nav/counts", headers=H).json()["agents"] == 1
    server.client.post(f"{P}/messages/approve", json={"ids": [held]}, headers=H)
    assert server.client.get("/api/ui/nav/counts", headers=H).json()["agents"] == 0


def test_chat_list_hides_person_keys_and_moves_stale_agents_to_older(server: Server) -> None:
    server.agent("nmcp_live", "Live", managed=True)
    server.agent("nmcp_new", "Recent")
    server.agent("nmcp_old", "Stale")
    server.post("direct:nmcp_old", "long ago")
    stale = (datetime.now(UTC) - timedelta(days=10)).isoformat()
    server.run(server.cache.agents.stamp_agent_seen("nmcp_old", stale))
    person = server.run(ak.mint(server.cache, label="phone", scope="admin", kind="person"))
    server.run(messaging.register(server.cache, prefix=person.prefix, display_name="Phone"))
    listed = server.client.get(f"{UI}/list", headers=H).json()
    assert {c["id"] for c in listed["recent"]} == {"direct:nmcp_live", "direct:nmcp_new"}
    assert [c["id"] for c in listed["older"]] == ["direct:nmcp_old"]
    # The paged list holds stored chats; the page above adds the agents not yet talked to.
    api = server.client.get(P, headers=H).json()
    assert [c["id"] for c in api["items"]] == ["direct:nmcp_old"]
    assert api["next_cursor"] is None


def test_an_agent_key_cannot_use_chat_routes(server: Server) -> None:
    minted = server.run(ak.mint(server.cache, label="bot", scope="admin", kind="agent"))
    remote = TestClient(mark_remote(server.app, scheme="https"))
    headers = {**H, "Authorization": f"Bearer {minted.token}"}
    assert remote.get(P, headers=headers).status_code == 403


async def test_routes_are_not_mcp_tools() -> None:
    svc = await make_service()
    try:
        names = await list_tool_names(await make_server(svc))
    finally:
        await svc.cache.close()
    assert not [n for n in names if n.startswith("agent_chats")]


def test_an_archived_group_refuses_posts_until_restored(server: Server) -> None:
    server.agent("nmcp_amy", "Builder")
    old = {"name": "Old", "members": ["nmcp_amy"]}
    made = server.client.post(GROUPS, json=old, headers=H).json()
    chat = made["chat"]["id"]
    assert server.client.patch(f"{P}/{chat}", json={"archived": True}, headers=H).json()["archived"]
    assert [
        c["id"] for c in server.client.get(f"{P}?archived=true", headers=H).json()["items"]
    ] == [chat]
    assert chat not in {c["id"] for c in server.client.get(P, headers=H).json()["items"]}
    refused = server.client.post(f"{P}/{chat}/posts", json={"body": "hi"}, headers=H)
    assert refused.status_code == 409
    server.client.patch(f"{P}/{chat}", json={"archived": False}, headers=H)
    assert server.post(chat, "hi")["recipients"][0]["prefix"] == "nmcp_amy"


@pytest.mark.parametrize(
    "bad",
    [{"mode": "sometimes"}, {"members": ["nobody"]}],
    ids=["bad-mode", "unknown-member"],
)
def test_a_refused_change_leaves_the_chat_as_it_was(server: Server, bad: dict[str, Any]) -> None:
    # A rename in the same PATCH was stored before the refusal and the caller was told 422.
    server.agent("nmcp_amy", "Builder")
    chat = server.client.post(
        GROUPS, json={"name": "Old", "members": ["nmcp_amy"]}, headers=H
    ).json()["chat"]["id"]
    r = server.client.patch(f"{P}/{chat}", json={"name": "New", "archived": True, **bad}, headers=H)
    assert r.status_code == 422, r.text
    after = server.client.get(f"{P}/{chat}", headers=H).json()
    assert (after["title"], after["archived"]) == ("Old", False)


def test_a_group_needs_real_agents_and_a_name(server: Server) -> None:
    server.agent("nmcp_amy", "Builder")
    no_name = server.client.post(GROUPS, json={"name": " ", "members": ["nmcp_amy"]}, headers=H)
    assert no_name.status_code == 422
    stranger = server.client.post(GROUPS, json={"name": "G", "members": ["nobody"]}, headers=H)
    assert (stranger.status_code, stranger.json()["details"]["field"]) == (422, "members")


def test_a_removed_agent_says_so_and_cannot_join_a_new_group(server: Server) -> None:
    minted = server.run(ak.mint(server.cache, label="bot", scope="write", kind="agent"))
    prefix = minted.prefix
    server.agent(prefix, "Testing")
    server.post(f"direct:{prefix}", "hi")
    server.run(ak.revoke(server.cache, prefix=prefix))
    member = server.view(f"direct:{prefix}")["chat"]["members"][0]
    assert (member["state"], member["state_text"]) == ("removed", "Removed")
    lists = server.client.get(f"{UI}/list", headers=H).json()
    listed = next(c for c in lists["older"] if c["id"] == f"direct:{prefix}")
    assert listed["members"][0]["state"] == "removed"
    refused = server.client.post(GROUPS, json={"name": "G", "members": [prefix]}, headers=H)
    assert refused.status_code == 422
    reason = refused.json()["details"]["reason"]
    assert reason == "Testing was removed and can no longer get messages"


def test_an_unstarted_direct_chat_opens_empty(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True)
    view = server.view("direct:nmcp_plan")
    assert (view["chat"]["title"], view["posts"], view["chat"]["last_activity_at"]) == (
        "Planner", [], None,
    )  # fmt: skip
    missing = server.client.get(f"{UI}/direct:nobody/view", headers=H)
    assert missing.status_code == 404


def test_an_answer_counts_its_stored_steps_and_lists_them(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True)
    asked = server.post("direct:nmcp_plan", "go")
    answer = server.run(
        messaging.send_post(
            server.cache, server.wake, from_prefix="nmcp_plan", to_prefixes=[LOCAL], body="done"
        )
    )
    turn = server.run(
        server.cache.agents.add_agent_turn(agent_id, message_id=asked["id"], peer=LOCAL, attempt=1)
    )
    steps = [
        {"id": "s1", "label": "Read a.py", "outcome": "done"},
        {"id": "h1", "label": "Helper: Check", "outcome": "stopped", "kind": "helper"},
        {"id": "s2", "label": "Run tests", "outcome": "failed", "parent": "h1"},
    ]
    server.run(server.cache.agents.set_turn_steps(turn.id, steps))
    server.run(
        server.cache.agents.update_agent_turn(
            turn.id, outcome="done", reply_message_id=answer.messages[0].id
        )
    )
    posts = server.view("direct:nmcp_plan")["posts"]
    assert [(p["body"], p["steps"]) for p in posts] == [("go", 0), ("done", 3)]
    r = server.client.get(f"{UI}/posts/{answer.messages[0].id}/steps", headers=H)
    assert r.status_code == 200, r.text
    # Steps stored before helpers existed read as the agent's own tool calls.
    assert r.json() == {"items": [{"kind": "tool", "parent": "", **step} for step in steps]}


def test_an_answer_given_after_a_restart_says_so(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True)
    asked = server.post("direct:nmcp_plan", "go")

    def answer(body: str, attempt: int) -> None:
        sent = server.run(
            messaging.send_post(
                server.cache, server.wake, from_prefix="nmcp_plan", to_prefixes=[LOCAL], body=body
            )
        )
        turn = server.run(
            server.cache.agents.add_agent_turn(
                agent_id, message_id=asked["id"], peer=LOCAL, attempt=attempt
            )
        )
        server.run(
            server.cache.agents.update_agent_turn(
                turn.id, outcome="done", reply_message_id=sent.messages[0].id
            )
        )

    answer("first try", 1)
    answer("second try", 2)
    posts = server.view("direct:nmcp_plan")["posts"]
    assert [(p["body"], p["after_restart"], p["steps"]) for p in posts] == [
        ("go", False, 0),
        ("first try", False, 0),
        ("second try", True, 0),
    ]


def test_a_stopped_answer_says_so(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True)
    asked = server.post("direct:nmcp_plan", "go")
    sent = server.run(
        messaging.send_post(
            server.cache, server.wake, from_prefix="nmcp_plan", to_prefixes=[LOCAL], body="half"
        )
    )
    turn = server.run(
        server.cache.agents.add_agent_turn(agent_id, message_id=asked["id"], peer=LOCAL, attempt=1)
    )
    server.run(
        server.cache.agents.update_agent_turn(
            turn.id, outcome="done", reply_message_id=sent.messages[0].id, error="stopped by you"
        )
    )
    posts = server.view("direct:nmcp_plan")["posts"]
    assert [(p["body"], p["stopped"]) for p in posts] == [("go", False), ("half", True)]


def test_a_message_stopped_before_any_answer_is_stopped_not_failed(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True)
    asked = server.post("direct:nmcp_plan", "go")
    message_id = asked["recipients"][0]["message_id"]
    turn = server.run(
        server.cache.agents.add_agent_turn(agent_id, message_id=message_id, peer=LOCAL, attempt=1)
    )
    server.run(
        server.cache.agents.mark_agent_messages_acked(
            [message_id], to_prefix="nmcp_plan", at="2026-12-16T09:00:00+00:00"
        )
    )
    server.run(
        server.cache.agents.update_agent_turn(turn.id, outcome="failed", error="stopped by you")
    )
    post = server.view("direct:nmcp_plan")["posts"][0]
    assert [(r["status"], r["reason"]) for r in post["recipients"]] == [("stopped", None)]


def test_send_now_and_stop_all_name_what_they_cannot_do(server: Server) -> None:
    r = server.client.post(f"{P}/direct:nobody/send-now", headers=H)
    assert r.status_code == 404
    server.agent("nmcp_plan", "Planner", managed=True)
    server.post("direct:nmcp_plan", "go")
    r = server.client.post(f"{P}/direct:nmcp_plan/send-now", headers=H)
    assert r.status_code == 409, r.text
    r = server.client.post(f"{P}/direct:nmcp_plan/stop-answers", headers=H)
    assert r.status_code == 409, r.text
    r = server.client.post(f"{P}/direct:nobody/stop-answers", headers=H)
    assert r.status_code == 404


def test_steps_of_an_unknown_post_are_not_found(server: Server) -> None:
    r = server.client.get(f"{UI}/posts/nope/steps", headers=H)
    assert r.status_code == 404


AT = "2026-12-17T10:00:00+00:00"


@pytest.mark.parametrize("fixture", ["agent_chats_list", "agent_chat_view", "agent_chat_post"])
def test_the_android_fixtures_have_only_fields_the_server_still_sends(
    server: Server, fixture: str
) -> None:
    from tests.web.test_android_fixtures_match_the_server import FIXTURES, _missing

    agent_id = server.agent("nmcp_plan", "Planner", managed=True, state="working")
    server.agent("nmcp_rev", "Reviewer")
    posted = server.post("direct:nmcp_plan", "go")
    server.held("nmcp_plan", "nmcp_rev")
    server.sup.progress[agent_id] = ProgressView(
        agent_id=agent_id, turn_id="t1", chat_id="direct:nmcp_plan", text="Hel", thinking="",
        steps=[{"id": "s1", "label": "Read a.py", "outcome": "running"}], more_steps=0, part=3,
        asking={"id": "k1", "label": "Run npm test", "detail": "npm test", "at": AT},
    )  # fmt: skip
    live = {
        "agent_chats_list": lambda: server.client.get(f"{UI}/list", headers=H).json(),
        "agent_chat_view": lambda: server.view("direct:nmcp_plan"),
        "agent_chat_post": lambda: posted,
    }[fixture]()
    recorded = json.loads((FIXTURES / f"{fixture}.json").read_text(encoding="utf-8"))
    gone = _missing(recorded, live, fixture)
    assert not gone, "the server no longer sends: " + ", ".join(gone)


def test_a_named_note_in_a_message_links_to_it(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True)
    note = server.client.post(
        "/api/v1/items", json={"title": "Release plan", "is_task": False}, headers=H
    ).json()
    server.post("direct:nmcp_plan", "Follow [[release plan]], not [[Nope]]")
    html = server.view("direct:nmcp_plan")["posts"][0]["rendered_body"]
    assert f'<a class="wikilink" href="/item/{note["id"]}">release plan</a>' in html
    assert "[[Nope]]" in html
    assert "data-create-title" not in html


def test_a_member_shows_the_role_the_person_gave_it(server: Server) -> None:
    agent_id = server.agent("nmcp_test", "Tester", managed=True)
    server.agent("nmcp_plan", "Planner", managed=True)
    server.run(
        server.cache.agents.update_managed_agent(agent_id, settings={"role": "Writes tests"})
    )
    members = server.view("direct:nmcp_test")["chat"]["members"]
    assert [(m["name"], m["role"]) for m in members] == [("Tester", "Writes tests")]
    assert server.view("direct:nmcp_plan")["chat"]["members"][0]["role"] is None


def _answer(server: Server, sender: str, body: str) -> None:
    server.run(
        messaging.send_post(
            server.cache, server.wake, from_prefix=sender, to_prefixes=[LOCAL], body=body
        )
    )


def test_search_finds_posts_across_chats_newest_first(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True)
    server.agent("nmcp_test", "Tester", managed=True)
    server.post("direct:nmcp_plan", "When is the RELEASE?")
    _answer(server, "nmcp_plan", "The release is Friday.\n\nTag it first.")
    _answer(server, "nmcp_test", "All tests pass; nothing about 50%_ here")
    r = server.client.get(f"{UI}/search", params={"q": "release"}, headers=H)
    assert r.status_code == 200, r.text
    found = r.json()["items"]
    # A hit names the agent and the conversation, as the lists do.
    assert [(f["chat_title"], f["author"], f["snippet"]) for f in found] == [
        ("Planner · First conversation", "Planner", "The release is Friday. Tag it first."),
        ("Planner · First conversation", "You", "When is the RELEASE?"),
    ]
    assert found[0]["chat_id"] == "direct:nmcp_plan" and found[0]["post_id"]
    odd = server.client.get(f"{UI}/search", params={"q": "50%_"}, headers=H).json()["items"]
    assert [f["chat_title"] for f in odd] == ["Tester · First conversation"]
    assert server.client.get(f"{UI}/search", params={"q": "50%x"}, headers=H).json()["items"] == []


def test_search_inside_one_chat_and_a_long_post_gives_a_snippet(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True)
    server.agent("nmcp_test", "Tester", managed=True)
    _answer(server, "nmcp_plan", "word " * 40 + "needle " + "tail " * 40)
    _answer(server, "nmcp_test", "a needle too")
    r = server.client.get(
        f"{UI}/search", params={"q": "needle", "chat_id": "direct:nmcp_plan"}, headers=H
    )
    (only,) = r.json()["items"]
    assert only["snippet"].startswith("…") and only["snippet"].endswith("…")
    assert "needle" in only["snippet"] and len(only["snippet"]) <= 162


def test_a_snippet_keeps_literal_code_and_reads_only_around_the_match(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True)
    _answer(server, "nmcp_plan", "**Rename** `__init__` in List<T>")
    _answer(server, "nmcp_plan", "[" * 60_000 + " **needle** at the end")
    search = lambda q: server.client.get(f"{UI}/search", params={"q": q}, headers=H).json()  # noqa: E731
    assert search("init")["items"][0]["snippet"] == "Rename __init__ in List<T>"
    began = time.perf_counter()
    (only,) = search("needle")["items"]
    assert time.perf_counter() - began < 5, "cleaning up the whole message takes minutes"
    assert only["snippet"].startswith("…[") and only["snippet"].endswith("[ needle at the end")


def test_a_snippet_shows_the_match_after_letters_that_grow_in_lower_case(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True)
    _answer(server, "nmcp_plan", "İ" * 1000 + " Needle at the end")
    r = server.client.get(f"{UI}/search", params={"q": "needle"}, headers=H)
    (only,) = r.json()["items"]
    assert only["snippet"].startswith("…İ") and only["snippet"].endswith("İ Needle at the end")


def _group(server: Server, name: str, members: list[str]) -> dict[str, Any]:
    r = server.client.post(GROUPS, json={"name": name, "members": members}, headers=H)
    assert r.status_code == 201, r.text
    return dict(r.json()["chat"])


def _search(server: Server, q: str, within: str) -> list[str]:
    r = server.client.get(f"{UI}/search", params={"q": q, "within": within}, headers=H)
    assert r.status_code == 200, r.text
    return [f["chat_title"] for f in r.json()["items"]]


def test_search_looks_only_where_the_list_is(server: Server) -> None:
    plan = server.agent("nmcp_plan", "Planner", managed=True)
    test = server.agent("nmcp_test", "Tester", managed=True)
    server.post("direct:nmcp_plan", "deploy plan for one")
    server.post("direct:nmcp_test", "deploy plan for two")
    group = _group(server, "Launch", ["nmcp_plan", "nmcp_test"])
    server.post(group["id"], "deploy plan for all")
    assert _search(server, "deploy", "agents") == [
        "Tester · First conversation",
        "Planner · First conversation",
    ]
    assert _search(server, "deploy", "groups") == ["Launch · First conversation"]
    assert _search(server, "deploy", f"agent:{plan}") == ["Planner · First conversation"]
    assert _search(server, "deploy", f"agent:{test}") == ["Tester · First conversation"]
    assert _search(server, "deploy", f"group:{group['group_id']}") == [
        "Launch · First conversation"
    ]


@pytest.mark.parametrize("within", ["chats", "agent:", "agent:nobody", "group:nobody"])
def test_search_names_a_wrong_place(server: Server, within: str) -> None:
    r = server.client.get(f"{UI}/search", params={"q": "deploy", "within": within}, headers=H)
    assert r.status_code in (404, 422), r.text


def test_a_new_conversation_is_named_after_its_first_message(server: Server) -> None:
    plan = server.agent("nmcp_plan", "Planner", managed=True)
    made = server.client.post(f"/api/v1/agents/{plan}/conversations", json={}, headers=H)
    assert made.status_code == 201, made.text
    chat_id = made.json()["chat"]["id"]
    page = server.client.get(f"/api/ui/agents/{plan}/view", headers=H).json()
    assert {r["chat"]["id"]: r["title"] for r in page["conversations"]}[chat_id] == (
        "New conversation"
    )
    server.post(chat_id, "\n  Write the @[Planner](person:nmcp_plan) release notes for 2.0  \nmore")
    server.post(chat_id, "a second message keeps the name")
    page = server.client.get(f"/api/ui/agents/{plan}/view", headers=H).json()
    assert {r["chat"]["id"]: r["title"] for r in page["conversations"]}[chat_id] == (
        "Write the Planner release notes for 2.0"
    )


def test_a_long_first_message_names_a_conversation_in_one_row() -> None:
    from notesmcp.services.agent_chats import NAME_FROM_MESSAGE, name_from_message

    name = name_from_message("word " * 40)
    assert len(name) == NAME_FROM_MESSAGE and name.endswith("…")


def test_search_needs_two_characters(server: Server) -> None:
    r = server.client.get(f"{UI}/search", params={"q": " a "}, headers=H)
    assert r.status_code == 422


def test_a_chat_exports_as_markdown_oldest_first(server: Server) -> None:
    server.agent("nmcp_plan", "Planner", managed=True)
    asked = server.post("direct:nmcp_plan", "When is the release?")
    server.run(
        messaging.send_post(
            server.cache,
            server.wake,
            from_prefix="nmcp_plan",
            to_prefixes=[LOCAL],
            body="Friday.\n\n## Steps\n- tag it",
            reply_to=asked["id"],
        )
    )
    r = server.client.get(f"{UI}/direct:nmcp_plan/export", headers=H)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/markdown")
    assert r.headers["content-disposition"].startswith("attachment;")
    assert "chat-planner-" in r.headers["content-disposition"]
    text = r.text
    assert text.startswith("# Planner\n")
    you, planner = text.index("**You** · "), text.index("**Planner** · ")
    assert you < planner
    assert "When is the release?" in text
    assert "> Replying to You: When is the release?" in text
    assert "Friday.\n\n## Steps\n- tag it" in text


def test_exporting_a_chat_that_does_not_exist_is_not_found(server: Server) -> None:
    r = server.client.get(f"{UI}/group:01JFNOPE00000000000000000/export", headers=H)
    assert r.status_code == 404


def test_an_answer_says_how_long_its_turn_took(server: Server) -> None:
    agent_id = server.agent("nmcp_plan", "Planner", managed=True)
    asked = server.post("direct:nmcp_plan", "go")
    answer = server.run(
        messaging.send_post(
            server.cache, server.wake, from_prefix="nmcp_plan", to_prefixes=[LOCAL], body="done"
        )
    )
    turn = server.run(
        server.cache.agents.add_agent_turn(agent_id, message_id=asked["id"], peer=LOCAL, attempt=1)
    )
    server.run(
        server.cache.agents.update_agent_turn(
            turn.id, outcome="done", reply_message_id=answer.messages[0].id
        )
    )

    async def times() -> None:
        async with server.cache.transaction():
            await server.cache._db.execute(
                "UPDATE agent_turns SET started_at = ?, ended_at = ? WHERE id = ?",
                ("2026-12-14T10:00:00+00:00", "2026-12-14T10:01:02.600000+00:00", turn.id),
            )

    server.run(times())
    posts = server.view("direct:nmcp_plan")["posts"]
    assert [(p["body"], p["took_s"]) for p in posts] == [("go", None), ("done", 63)]
    exported = server.client.get(f"{UI}/direct:nmcp_plan/export", headers=H).text
    assert "done\n\n_Took 1:03._" in exported


def _long_chat(server: Server, count: int) -> list[str]:
    """``count`` notes to the planner, oldest first, as post ids."""
    server.agent("nmcp_plan", "Planner", managed=True)
    return [server.post("direct:nmcp_plan", f"note {n}")["id"] for n in range(count)]


def test_a_view_through_a_post_holds_every_post_from_it_to_the_newest(server: Server) -> None:
    ids = _long_chat(server, 60)
    plain = server.view("direct:nmcp_plan")
    assert ids[0] not in [p["id"] for p in plain["posts"]] and plain["next_cursor"]
    r = server.client.get(f"{UI}/direct:nmcp_plan/view", params={"through": ids[0]}, headers=H)
    assert r.status_code == 200, r.text
    assert [p["id"] for p in r.json()["posts"]] == ids
    assert r.json()["next_cursor"] is None


def test_a_view_through_a_post_keeps_a_few_earlier_ones_and_a_cursor(server: Server) -> None:
    ids = _long_chat(server, 60)
    r = server.client.get(f"{UI}/direct:nmcp_plan/view", params={"through": ids[20]}, headers=H)
    shown = [p["id"] for p in r.json()["posts"]]
    assert shown == ids[10:] and r.json()["next_cursor"] == ids[10]


@pytest.mark.parametrize("chat_id", ["direct:nmcp_plan", "direct:nmcp_code"])
def test_a_view_through_a_post_not_in_the_chat_is_not_found(server: Server, chat_id: str) -> None:
    _long_chat(server, 2)
    server.agent("nmcp_code", "Coder", managed=True)
    other = server.post("direct:nmcp_code", "elsewhere")["id"]
    target = other if chat_id == "direct:nmcp_plan" else "01JFNOPE00000000000000000"
    r = server.client.get(f"{UI}/{chat_id}/view", params={"through": target}, headers=H)
    assert r.status_code == 404, r.text


def test_a_post_too_far_back_is_refused_by_name(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.services import agent_chat_views

    ids = _long_chat(server, 8)
    monkeypatch.setattr(agent_chat_views, "REVEAL_MAX", 5)
    r = server.client.get(f"{UI}/direct:nmcp_plan/view", params={"through": ids[0]}, headers=H)
    assert r.status_code == 422, r.text
    assert "5" in r.text
