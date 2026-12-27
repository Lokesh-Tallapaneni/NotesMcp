"""The agent-sessions routes: who may call them, and from where.

A fake supervisor records the calls; the real one is tested in tests/agent_sessions and
tests/services/test_agent_sessions_service.py.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.core.errors import ConfigError
from notesmcp.security import api_keys as ak
from notesmcp.security.public_listener import mark_remote
from notesmcp.security.session import COOKIE_NAME
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator, sign_in

P = "/api/v1/agents"
MASTER = "agent-sessions-api-key"
H = {"X-Requested-With": "NotesMCP"}


class FakeSupervisor:
    pair_limit = 7

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def attach_command(self, agent_id: str) -> str | None:
        return "codex --remote ws://127.0.0.1:1"

    def models_of(self, agent_id: str) -> None:
        return None

    def count_asks(self) -> int:
        return 0

    async def switch(self, agent_id: str) -> bool:
        return False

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
        self.agg = asyncio.run(_build_aggregator(master_key=MASTER))
        self.app = create_app(service=self.agg)
        self.sup = FakeSupervisor()
        self.app.state.agent_supervisor = self.sup
        self.local = TestClient(self.app)
        # Adding an agent needs a sign-in, and once one exists this computer alone is not you.
        sign_in(self.local, MASTER)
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
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", MASTER)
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
    assert {r["runtime"] for r in listed["runtimes"]} == {"claude", "codex", "hermes", "opencode"}
    one = server.local.get(f"{P}/{made['id']}", headers=H).json()
    assert one["attach_command"] == "codex --remote ws://127.0.0.1:1"


def test_a_create_that_cannot_start_the_agent_leaves_nothing(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(agent_id: str) -> None:
        raise ConfigError("agents run in another NotesMCP server on this database")

    keys = len(asyncio.run(server.agg.cache.list_api_keys()))
    body = {"name": "Planner", "runtime": "claude", "workdir": str(server.folder)}
    with monkeypatch.context() as patch:
        patch.setattr(server.sup, "start_agent", broken)
        assert server.local.post(P, json=body, headers=H).status_code >= 400
    # Nothing a later server start would run, no working key, and the name is free again.
    assert server.local.get(P, headers=H).json()["items"] == []
    live = [k for k in asyncio.run(server.agg.cache.list_api_keys()) if k["revoked_at"] is None]
    assert len(live) <= keys
    server.create("Planner")


def test_each_runtime_says_whether_it_asks_before_commands(server: Server) -> None:
    listed = server.local.get(f"{P}/runtimes", headers=H).json()
    runtimes = listed["items"] if isinstance(listed, dict) else listed
    asks = {r["runtime"]: r["asks_before_commands"] for r in runtimes}
    assert asks == {"claude": True, "codex": False, "hermes": False, "opencode": True}


def test_duplicate_name_is_409(server: Server) -> None:
    server.create("Planner")
    body = {"name": "PLANNER", "runtime": "claude", "workdir": str(server.folder)}
    assert server.local.post(P, json=body, headers=H).status_code == 409


def test_missing_folder_is_422_on_workdir(server: Server) -> None:
    body = {"name": "A", "runtime": "claude", "workdir": str(server.folder / "nope")}
    r = server.local.post(P, json=body, headers=H)
    assert r.status_code == 422
    assert r.json()["details"]["field"] == "workdir"


def test_remote_caller_cannot_change_an_agent(server: Server) -> None:
    made = server.create()
    r = server.remote.patch(
        f"{P}/{made['id']}", json={"permission_mode": "edit"}, headers=server.token()
    )
    assert (r.status_code, r.json()["code"]) == (403, "local_only")
    assert "only on the computer NotesMCP runs on" in r.json()["message"]


def test_a_person_away_from_this_computer_can_delete_an_agent(server: Server) -> None:
    # Deleting takes power away: a phone can stop an agent that misbehaves.
    made = server.create()
    r = server.remote.delete(f"{P}/{made['id']}", headers=server.token())
    assert r.status_code == 204, r.text
    assert server.local.get(P, headers=H).json()["items"] == []


@pytest.mark.parametrize("mode", ["read-only", "edit", "ask"])
def test_a_signed_in_phone_may_add_an_agent_without_full_access(server: Server, mode: str) -> None:
    body = {
        "name": "Phone",
        "runtime": "claude",
        "workdir": str(server.folder),
        "permission_mode": mode,
    }
    r = server.remote.post(P, json=body, headers=server.token())
    assert r.status_code == 201, r.text
    assert r.json()["permission_mode"] == mode


def test_a_key_from_another_device_cannot_give_full_access(server: Server) -> None:
    body = {
        "name": "Phone",
        "runtime": "claude",
        "workdir": str(server.folder),
        "permission_mode": "full",
    }
    r = server.remote.post(P, json=body, headers=server.token())
    assert (r.status_code, r.json()["code"]) == (403, "local_only")
    assert "give an agent full access" in r.json()["message"]
    assert server.local.get(P, headers=H).json()["items"] == []


def _full(server: Server, **changes: Any) -> dict[str, Any]:
    body = {
        "name": "Elsewhere",
        "runtime": "claude",
        "workdir": str(server.folder),
        "permission_mode": "full",
        "runs_unasked_ok": True,
    }
    return {**body, **changes}


@pytest.mark.parametrize(
    "changes", [{}, {"runtime": "codex", "permission_mode": "read-only"}, {"runtime": "hermes"}]
)
def test_a_signed_in_person_elsewhere_may_add_an_agent_that_runs_any_command(
    server: Server, changes: dict[str, str]
) -> None:
    sign_in(server.remote, MASTER)
    assert server.remote.get(P, headers=H).json()["full_here"] is True
    r = server.remote.post(P, json=_full(server, **changes), headers=H)
    assert r.status_code == 201, r.text


@pytest.mark.parametrize(
    "changes",
    [
        {"runs_unasked_ok": False},
        {"runs_unasked_ok": "yes"},
        {"runs_unasked_ok": None, "runtime": "codex", "permission_mode": "read-only"},
    ],
)
def test_elsewhere_the_server_itself_asks_for_the_confirmation(
    server: Server, changes: dict[str, Any]
) -> None:
    sign_in(server.remote, MASTER)
    r = server.remote.post(P, json=_full(server, **changes), headers=H)
    assert r.status_code == 422 and "runs_unasked_ok" in r.text
    assert server.local.get(P, headers=H).json()["items"] == []


def test_a_key_sent_beside_a_session_cookie_still_acts_as_the_key(server: Server) -> None:
    sign_in(server.remote, MASTER)
    r = server.remote.post(P, json=_full(server), headers=server.token())
    assert (r.status_code, r.json()["code"]) == (403, "local_only")


def test_folders_open_here_and_for_a_signed_in_person_elsewhere_but_not_for_a_key(
    server: Server,
) -> None:
    (server.folder / "app").mkdir()
    ask = {"path": str(server.folder)}
    r = server.remote.get(f"{P}/folders", params=ask, headers=server.token())
    assert (r.status_code, r.json()["code"]) == (403, "local_only")
    sign_in(server.remote, MASTER)
    for client in (server.local, server.remote):
        r = client.get(f"{P}/folders", params=ask, headers=H)
        assert r.status_code == 200, r.text
        assert [f["name"] for f in r.json()["folders"]] == ["app"]
    r = server.local.get(f"{P}/folders", params=ask, headers=server.token("agent"))
    assert r.status_code == 403
    r = server.local.get(f"{P}/folders", params={"path": "nope"}, headers=H)
    assert (r.status_code, r.json()["details"]["field"]) == (422, "path")


def test_an_ended_session_elsewhere_cannot_give_full_access(server: Server) -> None:
    forged = {**H, "Cookie": f"{COOKIE_NAME}=forged"}
    assert server.remote.post(P, json=_full(server), headers=forged).status_code == 401
    assert server.local.get(P, headers=H).json()["items"] == []


def test_the_list_says_where_full_access_can_be_given_and_offers_folders(server: Server) -> None:
    made = server.create()
    local = server.local.get(P, headers=H).json()
    remote = server.remote.get(P, headers=server.token()).json()
    assert (local["full_here"], remote["full_here"]) == (True, False)
    assert local["workdirs"] == remote["workdirs"] == [made["workdir"]]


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


def test_an_agent_created_remotely_comes_back_without_the_attach_command(server: Server) -> None:
    body = {"name": "Phone", "runtime": "claude", "workdir": str(server.folder)}
    made = server.remote.post(P, json=body, headers={**H, **server.token()})
    assert made.status_code == 201, made.text
    assert made.json()["attach_command"] is None
    local = server.local.get(f"{P}/{made.json()['id']}", headers=H).json()
    assert local["attach_command"] is not None


@pytest.mark.parametrize(
    ("method", "suffix"),
    [("GET", ""), ("POST", "/{id}/start"), ("DELETE", "/{id}")],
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


def test_resume_pair(server: Server) -> None:
    made = server.create()
    pair = f"nmcp_peer|{made['key_prefix']}"
    cache = server.agg.cache
    chat = asyncio.run(
        cache.agents.ensure_pair_chat(
            "nmcp_peer", made["key_prefix"], mode="auto", now="2026-12-13"
        )
    )
    asyncio.run(cache.agents.update_chat(chat.id, paused_at="2026-12-13"))
    r = server.remote.post(f"{P}/pairs/resume", json={"pair": pair}, headers=server.token())
    assert r.status_code == 200, r.text
    assert ("resume", chat.id) in server.sup.calls
    missing = server.local.post(f"{P}/pairs/resume", json={"pair": "a|b"}, headers=H)
    assert missing.status_code == 404


def test_runtimes_route(server: Server) -> None:
    runtimes = server.local.get(f"{P}/runtimes", headers=H).json()["items"]
    assert [r["runtime"] for r in runtimes] == ["claude", "codex", "hermes", "opencode"]
    assert all(isinstance(r["available"], bool) for r in runtimes)


@pytest.mark.parametrize("mode", ["read-only", "edit"])
def test_an_agent_that_runs_commands_without_asking_is_added_only_on_this_computer(
    server: Server, mode: str
) -> None:
    body = {
        "name": "Phone",
        "runtime": "hermes",
        "workdir": str(server.folder),
        "permission_mode": mode,
    }
    r = server.remote.post(P, json=body, headers=server.token())
    assert (r.status_code, r.json()["code"]) == (403, "local_only")
    assert "add an agent that runs commands without asking" in r.json()["message"]
    assert server.local.get(P, headers=H).json()["items"] == []
    assert server.local.post(P, json=body, headers=H).status_code == 201
