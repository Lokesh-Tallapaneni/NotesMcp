"""While managed agents exist, a keyless call from this computer is not the person.

A managed agent can run shell commands here, so it could otherwise ``curl`` the person-only
routes (approving its own held messages, switching a chat to Auto) without its key.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from veloce import TestClient

from notesmcp.agents import messaging
from notesmcp.core.errors import ConfigError
from notesmcp.desktop.instance import InstanceLock, ask_running
from notesmcp.security import api_keys as ak
from notesmcp.services import agent_sessions
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator
from tests.web.test_agent_sessions_api import FakeSupervisor

MASTER = "agents-need-sign-in-key"
H = {"X-Requested-With": "NotesMCP"}
COUNTS = "/api/ui/nav/counts"
SESSIONS = "/api/v1/agents"


class Server:
    def __init__(self, tmp: Path) -> None:
        self.agg = asyncio.run(_build_aggregator(master_key=MASTER))
        self.cache = self.agg.cache
        self.app = create_app(service=self.agg)
        self.app.state.agent_supervisor = FakeSupervisor()
        self.client = TestClient(self.app)
        self.folder = tmp / "work"
        self.folder.mkdir()

    def add_agent(self, agent_id: str = "id-planner") -> str:
        asyncio.run(messaging.register(self.cache, prefix="planner1", display_name="Planner"))
        asyncio.run(
            self.cache.agents.add_managed_agent(
                agent_id=agent_id, name="Planner", runtime="claude", workdir=str(self.folder),
                permission_mode="full", key_prefix="planner1", settings={},
            )
        )  # fmt: skip
        store = self.app.state.get("app_settings_store")
        if store is not None:
            store.forget_snapshot()  # as the create route does
        return agent_id

    def sign_in(self) -> None:
        r = self.client.post(
            "/settings/login", data={"passphrase": MASTER, "next": "/"}, follow_redirects=False
        )
        assert r.status_code == 303, r.text

    def key(self) -> dict[str, str]:
        minted = asyncio.run(ak.mint(self.cache, label="script", scope="admin", kind="person"))
        return {**H, "Authorization": f"Bearer {minted.token}"}


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", MASTER)
    s = Server(tmp_path)
    yield s
    asyncio.run(s.cache.close())


def test_without_agents_this_computer_is_still_the_person(server: Server) -> None:
    assert server.client.get(COUNTS, headers=H).status_code == 200


def test_with_an_agent_a_keyless_call_from_this_computer_must_sign_in(server: Server) -> None:
    server.add_agent()
    r = server.client.get(COUNTS, headers=H)
    assert r.status_code == 401
    body = r.json()
    assert body["code"] == "session_required"
    assert "agent" in body["message"].lower()


def test_an_agent_cannot_approve_its_own_held_messages_without_a_key(server: Server) -> None:
    server.add_agent()
    r = server.client.post("/api/v1/agent-chats/messages/approve", json={"ids": ["x"]}, headers=H)
    assert r.status_code == 401
    assert r.json()["code"] == "session_required"


def test_a_signed_in_browser_keeps_working_with_agents(server: Server) -> None:
    server.add_agent()
    server.sign_in()
    assert server.client.get(COUNTS, headers=H).status_code == 200


def test_a_script_with_a_key_keeps_working_with_agents(server: Server) -> None:
    server.add_agent()
    assert server.client.get(COUNTS, headers=server.key()).status_code == 200


def test_a_page_from_this_computer_asks_to_sign_in_while_agents_exist(server: Server) -> None:
    server.add_agent()
    r = server.client.get("/agents", follow_redirects=False)
    assert r.status_code in (302, 303)
    assert r.headers["location"].startswith("/settings/login")


def test_the_push_channel_refuses_the_persons_inbox_without_a_sign_in(server: Server) -> None:
    server.add_agent()
    sender = asyncio.run(ak.mint(server.cache, label="sender", scope="write", kind="agent"))
    auth = {"Authorization": f"Bearer {sender.token}"}
    server.client.post("/api/v1/messages/peers/me", json={"display_name": "Sender"}, headers=auth)
    with server.client.websocket_connect("/api/v1/messages/ws") as ws:
        server.client.post(
            "/api/v1/messages", json={"to_prefix": "__local__", "body": "hi"}, headers=auth
        )
        with pytest.raises(Exception) as closed:
            ws.receive_json()
    assert "4001" in str(closed.value)


def test_creating_the_first_agent_needs_a_sign_in(server: Server) -> None:
    body = {"name": "Planner", "runtime": "claude", "workdir": str(server.folder)}
    r = server.client.post(SESSIONS, json=body, headers=H)
    assert r.status_code == 401
    assert r.json()["code"] == "session_required"
    server.sign_in()
    assert server.client.post(SESSIONS, json=body, headers=H).status_code == 201


class _RefusingSupervisor(FakeSupervisor):
    async def start_agent(self, agent_id: str) -> None:
        raise ConfigError("agents are already run by another NotesMCP server")


@pytest.mark.parametrize("removed", [True, False])
def test_an_agent_whose_start_fails_ends_keyless_access_only_if_it_stays(
    server: Server, monkeypatch: pytest.MonkeyPatch, removed: bool
) -> None:
    # Where its removal fails too the agent is still there, and a keyless call must not still
    # pass as the person.
    async def broken(*_: object) -> None:
        raise RuntimeError("disk full")

    if not removed:
        monkeypatch.setattr(agent_sessions, "delete_agent", broken)
    server.app.state.agent_supervisor = _RefusingSupervisor()
    server.sign_in()
    fresh = TestClient(server.app)
    assert fresh.get(COUNTS, headers=H).status_code == 200
    body = {"name": "Planner", "runtime": "claude", "workdir": str(server.folder)}
    failed = server.client.post(SESSIONS, json=body, headers=H)
    assert failed.status_code >= 400
    assert "another NotesMCP server" in failed.json()["message"]
    assert fresh.get(COUNTS, headers=H).status_code == (200 if removed else 401)


def test_deleting_the_last_agent_gives_this_computer_back(server: Server) -> None:
    server.sign_in()
    body = {"name": "Planner", "runtime": "claude", "workdir": str(server.folder)}
    made = server.client.post(SESSIONS, json=body, headers=H).json()
    fresh = TestClient(server.app)
    assert fresh.get(COUNTS, headers=H).status_code == 401
    assert server.client.delete(f"{SESSIONS}/{made['id']}", headers=H).status_code in (200, 204)
    assert fresh.get(COUNTS, headers=H).status_code == 200


def test_the_sign_in_page_says_why_it_asks_on_this_computer(server: Server) -> None:
    before = server.client.get("/settings/login").text
    assert "Agents run on this computer" not in before
    server.add_agent()
    after = server.client.get("/settings/login").text
    assert "Agents run on this computer" in after


@pytest.mark.parametrize("action", ["show", "quit"])
def test_the_desktop_app_is_still_controlled_from_a_second_launch_with_agents(
    tmp_path: Path, action: str
) -> None:
    server = Server(tmp_path)
    server.add_agent()
    calls: list[str] = []
    server.app.state.desktop_token = "t0k"
    server.app.state.desktop_show = lambda: calls.append("show")
    server.app.state.desktop_quit = lambda: calls.append("quit")
    running = InstanceLock.acquire(tmp_path / "app")
    assert running is not None
    running.write_runtime(port=40123, token="t0k")

    def forward(request: httpx.Request) -> httpx.Response:
        answer = server.client.post(request.url.path, headers=dict(request.headers))
        return httpx.Response(answer.status_code)

    try:
        assert ask_running(
            tmp_path / "app", action, wait_secs=1, transport=httpx.MockTransport(forward)
        )
    finally:
        running.release()
    assert calls == [action]
