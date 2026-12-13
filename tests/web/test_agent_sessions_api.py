"""The agent-sessions routes: who may call them, and from where.

A fake supervisor records the calls; the real one is tested in tests/agent_sessions and
tests/services/test_agent_sessions_service.py.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from notesmcp.security.public_listener import mark_remote
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

P = "/api/v1/agent-sessions"
H = {"X-Requested-With": "NotesMCP"}


class FakeSupervisor:
    pair_limit = 7

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def attach_command(self, agent_id: str) -> str | None:
        return "codex --remote ws://127.0.0.1:1"

    def forget_state_folder(self, agent_id: str) -> None:
        self.calls.append(("forget", agent_id))

    async def start_agent(self, agent_id: str) -> None:
        self.calls.append(("start", agent_id))

    async def stop_agent(self, agent_id: str) -> None:
        self.calls.append(("stop", agent_id))

    async def restart_agent(self, agent_id: str) -> None:
        self.calls.append(("restart", agent_id))

    async def resume_chat(self, chat_id: str) -> None:
        self.calls.append(("resume", chat_id))


class Server:
    def __init__(self, tmp: Path) -> None:
        self.agg = asyncio.run(_build_aggregator(master_key="agent-sessions-api-key"))
        self.app = create_app(service=self.agg)
        self.sup = FakeSupervisor()
        self.app.state.agent_supervisor = self.sup
        self.local = TestClient(self.app)
        self.remote = TestClient(mark_remote(self.app, scheme="https"))
        self.folder = tmp / "work"
        self.folder.mkdir()

    def token(self, kind: str = "person") -> dict[str, str]:
        minted = asyncio.run(ak.mint(self.agg.cache, label=kind, scope="admin", kind=kind))
        return {**H, "Authorization": f"Bearer {minted.token}"}

    def create(self, name: str = "Planner") -> dict[str, Any]:
        body = {"name": name, "runtime": "claude", "workdir": str(self.folder)}
        r = self.local.post(P, json=body, headers=H)
        assert r.status_code == 201, r.text
        return dict(r.json())


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    s = Server(tmp_path)
    yield s
    asyncio.run(s.agg.cache.close())


def test_create_list_and_get(server: Server) -> None:
    made = server.create()
    assert made["state_text"] and made["runtime_label"] == "Claude Code"
    assert ("start", made["id"]) in server.sup.calls
    listed = server.local.get(P, headers=H).json()
    assert [a["id"] for a in listed["items"]] == [made["id"]]
    assert listed["running"] is True and listed["can_manage"] is True
    assert listed["pair_limit"] == 7
    assert {r["runtime"] for r in listed["runtimes"]} == {"claude", "codex", "hermes"}
    one = server.local.get(f"{P}/{made['id']}", headers=H).json()
    assert one["attach_command"] == "codex --remote ws://127.0.0.1:1"


def test_duplicate_name_is_409(server: Server) -> None:
    server.create("Planner")
    body = {"name": "PLANNER", "runtime": "claude", "workdir": str(server.folder)}
    assert server.local.post(P, json=body, headers=H).status_code == 409


def test_missing_folder_is_422_on_workdir(server: Server) -> None:
    body = {"name": "A", "runtime": "claude", "workdir": str(server.folder / "nope")}
    r = server.local.post(P, json=body, headers=H)
    assert r.status_code == 422
    assert r.json()["details"]["field"] == "workdir"


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("POST", "", {"name": "B", "runtime": "claude", "workdir": "/tmp"}),
        ("PATCH", "/{id}", {"name": "Renamed"}),
        ("DELETE", "/{id}", None),
    ],
)
def test_remote_caller_cannot_create_change_or_delete(
    server: Server, method: str, suffix: str, body: object
) -> None:
    made = server.create()
    r = server.remote.request(
        method, P + suffix.format(id=made["id"]), json=body, headers=server.token()
    )
    assert (r.status_code, r.json()["code"]) == (403, "local_only")
    assert "only on the computer NotesMCP runs on" in r.json()["message"]


@pytest.mark.parametrize("action", ["start", "stop", "restart"])
def test_remote_person_may_start_and_stop(server: Server, action: str) -> None:
    made = server.create()
    r = server.remote.post(f"{P}/{made['id']}/{action}", headers=server.token())
    assert r.status_code == 200, r.text
    assert (action, made["id"]) in server.sup.calls


def test_remote_list_hides_the_attach_command(server: Server) -> None:
    server.create()
    listed = server.remote.get(P, headers=server.token()).json()
    assert listed["can_manage"] is False
    assert listed["items"][0]["attach_command"] is None


@pytest.mark.parametrize(
    ("method", "suffix"),
    [("GET", ""), ("POST", "/{id}/start"), ("GET", "/{id}/turns"), ("DELETE", "/{id}")],
)
def test_agent_key_is_refused(server: Server, method: str, suffix: str) -> None:
    made = server.create()
    r = server.local.request(
        method, P + suffix.format(id=made["id"]), headers=server.token(kind="agent")
    )
    assert (r.status_code, r.json()["code"]) == (403, "person_key_required")


def test_delete_revokes_the_key(server: Server) -> None:
    made = server.create()
    assert server.local.delete(f"{P}/{made['id']}", headers=H).status_code == 204
    assert ("stop", made["id"]) in server.sup.calls
    assert asyncio.run(server.agg.cache.get_active_api_key(made["key_prefix"])) is None
    assert server.local.get(f"{P}/{made['id']}", headers=H).status_code == 404


def test_turns_page(server: Server) -> None:
    made = server.create()
    page = server.local.get(f"{P}/{made['id']}/turns", headers=H).json()
    assert page == {"items": [], "next_cursor": None, "limit": 50, "total": None}


def test_resume_pair(server: Server) -> None:
    made = server.create()
    pair = f"nmcp_peer|{made['key_prefix']}"
    cache = server.agg.cache
    chat = asyncio.run(
        cache.ensure_pair_chat("nmcp_peer", made["key_prefix"], mode="auto", now="2026-12-13")
    )
    asyncio.run(cache.update_chat(chat.id, paused_at="2026-12-13"))
    r = server.remote.post(f"{P}/pairs/resume", json={"pair": pair}, headers=server.token())
    assert r.status_code == 200, r.text
    assert ("resume", chat.id) in server.sup.calls
    missing = server.local.post(f"{P}/pairs/resume", json={"pair": "a|b"}, headers=H)
    assert missing.status_code == 404


def test_runtimes_route(server: Server) -> None:
    runtimes = server.local.get(f"{P}/runtimes", headers=H).json()
    assert [r["runtime"] for r in runtimes] == ["claude", "codex", "hermes"]
    assert all(isinstance(r["available"], bool) for r in runtimes)


@pytest.mark.parametrize("fixture", ["agent_sessions_list", "agent_sessions_turns"])
def test_the_android_fixtures_have_only_fields_the_server_still_sends(
    server: Server, fixture: str
) -> None:
    from tests.web.test_android_fixtures_match_the_server import FIXTURES, _missing

    made = server.create()
    turn = asyncio.run(
        server.agg.cache.add_agent_turn(made["id"], message_id="m1", peer="ab12cd34", attempt=1)
    )
    asyncio.run(server.agg.cache.update_agent_turn(turn.id, outcome="failed", error="exited"))
    route = P if fixture == "agent_sessions_list" else f"{P}/{made['id']}/turns"
    live = server.local.get(route, headers=H)
    assert live.status_code == 200, live.text[:200]
    recorded = json.loads((FIXTURES / f"{fixture}.json").read_text(encoding="utf-8"))
    gone = _missing(recorded, live.json(), fixture)
    assert not gone, "the server no longer sends: " + ", ".join(gone)
