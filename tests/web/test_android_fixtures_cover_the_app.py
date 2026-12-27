"""Every answer the Android unit tests decode is held against the live route that sends it.

``test_android_fixtures_match_the_server.py`` compares the list and page reads; this module adds
the answers that need data first (an item, a comment, a link, an agent and its chat) and the
writes and errors the app decodes. ``test_every_fixture_is_compared_or_has_a_reason`` keeps it
that way: a fixture an Android test reads and no server test compares fails here.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from notesmcp.services.automation_agent_runs import advance
from notesmcp.services.automation_delivery import deliver_due
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator
from tests.web.test_agent_chats_api import MASTER, Server
from tests.web.test_android_fixtures_match_the_server import FIXTURES, H, _missing

ROOT = Path(__file__).resolve().parents[2]
ANDROID_TESTS = ROOT / "android" / "app" / "src"
COMPARING = (Path(__file__), Path(__file__).with_name("test_android_fixtures_match_the_server.py"))
V1 = "/api/v1"
UI = "/api/ui"

# Fixtures that are not a server answer: cases the web and Android helpers share, and the
# reviewed OpenAPI copy and the ids it was recorded with.
NOT_AN_ANSWER = {
    "linkify_cases": "shared NM.linkify / Linkify cases",
    "plain_titles": "shared NM.plainTitle / PlainTitle cases",
    "snooze_choices": "shared NM.snoozeChoices / SnoozeChoices cases",
    "shared_limits": "values the server, web and app all hold (SharedLimitsTest)",
    "error_codes": "every server error code and status (ErrorMapperCodesTest)",
    "due_on_day": "shared NM.dueOnDay / PickDate.keepTime cases",
    "capture_phrases": "shared parse_when / NM.parseCapture / QuickAddParser cases",
    "openapi": "the reviewed OpenAPI document",
    "_seed_ids": "the ids the fixtures were recorded with",
}


def _recorded(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _gone(name: str, live: Any) -> list[str]:
    return _missing(_recorded(name), live, name)


class Seeded:
    """One app with a project, tasks, a note, a child, a comment, a link and an archived item."""

    def __init__(self) -> None:
        self.client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
        self.project = self.make_project("Seed")
        self.task = self.add(
            "Task one", is_task=True, project_id=self.project, tags=["t"], due="2020-01-02"
        )
        self.blocked = self.add("Task two", is_task=True, project_id=self.project)
        self.note = self.add("Note", body="A note body")
        self.child = self.add("Child", is_task=True)
        self.send("PATCH", f"/items/{self.child}", {"parent_id": self.task})
        self.archived = self.add("Old", is_task=True)
        self.send("PATCH", f"/items/{self.archived}", {"archived": True})
        self.send("POST", "/comments", {"item_id": self.task, "body": "First comment"})
        self.send(
            "POST",
            "/links",
            {"from_item_id": self.task, "to_item_id": self.blocked, "link_type": "blocks"},
        )
        self.send(
            "POST",
            "/links",
            {"from_item_id": self.note, "to_item_id": self.task, "link_type": "references"},
        )
        upload = {"file_name": "a.txt", "content_base64": base64.b64encode(b"hello").decode()}
        self.send("POST", f"/items/{self.task}/attachments", upload)

    def send(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        r = self.client.request(method, V1 + path, json=body, headers=H)
        assert r.status_code < 300, (method, path, r.status_code, r.text[:200])
        return r.json()

    def add(self, title: str, **fields: Any) -> str:
        return str(self.send("POST", "/items", {"title": title, **fields})["id"])

    def make_project(self, name: str) -> str:
        return str(self.send("POST", "/projects", {"name": name})["id"])


@pytest.fixture(scope="module")
def seeded() -> Iterator[Seeded]:
    yield Seeded()


def _get(path: str) -> Callable[[Seeded], Any]:
    return lambda s: s.client.get(path.format(s=s), headers=H)


# (fixture, the request that answers it); ``{s.x}`` names an id from Seeded.
READS: list[tuple[str, Callable[[Seeded], Any]]] = [
    ("item_view_overdue", _get(UI + "/items/{s.task}/view")),
    ("item_view_with_attachment", _get(UI + "/items/{s.task}/view")),
    ("item_view_fanout_blocker", _get(UI + "/items/{s.task}/view")),
    ("item_view_due_today", _get(UI + "/items/{s.task}/view")),
    ("item_view_waiting", _get(UI + "/items/{s.blocked}/view")),
    ("item_view_snoozed", _get(UI + "/items/{s.blocked}/view")),
    ("item_view_done", _get(UI + "/items/{s.blocked}/view")),
    ("item_view_agent_created", _get(UI + "/items/{s.blocked}/view")),
    ("item_view_note", _get(UI + "/items/{s.note}/view")),
    ("item_view_note_long", _get(UI + "/items/{s.note}/view")),
    ("item_view_child", _get(UI + "/items/{s.child}/view")),
    ("item_view_archived", _get(UI + "/items/{s.archived}/view")),
    ("item_history", _get(V1 + "/changes?item_id={s.task}&limit=50")),
    ("item_comments_local", _get(V1 + "/items/{s.task}/comments")),
    ("item_attachments_text", _get(V1 + "/items/{s.task}/attachments")),
    ("find_items_archived", _get(V1 + "/queries/find-items?archived_only=true")),
    ("find_items_notes_compact", _get(V1 + "/queries/find-items?is_task=false&compact=true")),
    ("find_items_with_tag_names", _get(V1 + "/queries/find-items?limit=5")),
    ("search", _get(V1 + "/queries/search?q=Task&remote=off")),
    ("export", _get(V1 + "/export")),
    ("graph", _get(UI + "/graph")),
    ("health_api", _get(V1 + "/health")),
    ("palette", _get(UI + "/palette?q=Task")),
    ("project_get", _get(V1 + "/projects/{s.project}")),
    ("project_view", _get(UI + "/projects/{s.project}/view")),
    ("projects_people", _get(V1 + "/projects/{s.project}/people")),
    ("today_view_back_from_snooze", _get(UI + "/today/view")),
]


@pytest.mark.parametrize(("fixture", "ask"), READS, ids=[r[0] for r in READS])
def test_a_recorded_read_has_only_fields_the_server_still_sends(
    seeded: Seeded, fixture: str, ask: Callable[[Seeded], Any]
) -> None:
    r = ask(seeded)
    assert r.status_code == 200, r.text[:200]
    gone = _gone(fixture, r.json())
    assert not gone, "the server no longer sends: " + ", ".join(gone)


def _write(seeded: Seeded, fixture: str) -> Any:
    s = seeded
    fresh = s.add(f"For {fixture}", is_task=True)
    return {
        "item_create": lambda: s.send("POST", "/items", {"title": "Made", "is_task": True}),
        "item_done": lambda: s.send("PATCH", f"/items/{fresh}", {"done": True}),
        "item_patch_due": lambda: s.send("PATCH", f"/items/{fresh}", {"due": "2030-01-02"}),
        "links_add": lambda: s.send(
            "POST",
            "/links",
            {"from_item_id": fresh, "to_item_id": s.note, "link_type": "related_to"},
        ),
        "project_create": lambda: s.send("POST", "/projects", {"name": f"Made {fixture}"}),
        "saved_view_create": lambda: s.send(
            "POST", "/saved-views", {"scope": "tasks", "name": "Mine", "state": {"tab": "all"}}
        ),
        "tag_create": lambda: s.send("POST", "/tags", {"name": "fresh"}),
        "sources_sync_all_wait": lambda: s.send("POST", "/sources/sync", {}),
    }[fixture]()


WRITES = [
    "item_create",
    "item_done",
    "item_patch_due",
    "links_add",
    "project_create",
    "saved_view_create",
    "tag_create",
    "sources_sync_all_wait",
]


@pytest.mark.parametrize("fixture", WRITES)
def test_a_recorded_write_answer_has_only_fields_the_server_still_sends(
    seeded: Seeded, fixture: str
) -> None:
    gone = _gone(fixture, _write(seeded, fixture))
    assert not gone, "the server no longer sends: " + ", ".join(gone)


def test_the_recorded_archive_purge_has_only_fields_the_server_still_sends() -> None:
    s = Seeded()
    r = s.client.post(f"{V1}/archive/purge", json={"ids": [s.archived]}, headers=H)
    assert r.status_code == 200, r.text[:200]
    gone = _gone("archive_delete", r.json())
    assert not gone, "the server no longer sends: " + ", ".join(gone)


# --- errors ------------------------------------------------------------------------------------


def _errors(s: Seeded) -> dict[str, Any]:
    """Live error answers for the errors whose details the app reads."""
    c = s.client
    stale = c.patch(
        f"{V1}/items/{s.blocked}",
        json={"title": "x", "expected_updated_at": "2000-01-01T00:00:00Z"},
        headers=H,
    )
    cycle = c.post(
        f"{V1}/links",
        json={"from_item_id": s.blocked, "to_item_id": s.task, "link_type": "blocks"},
        headers=H,
    )
    return {
        "error_404_item": c.get(f"{V1}/items/01NOSUCHITEM0000000000000", headers=H),
        "error_422_validation": c.post(f"{V1}/items", json={"title": ""}, headers=H),
        "error_422_framework_missing_field": c.get(f"{V1}/queries/search", headers=H),
        "error_409_stale_edit": stale,
        "error_409_cycle": cycle,
        "error_409_blocked_by_dependencies": c.patch(
            f"{V1}/items/{s.blocked}", json={"done": True}, headers=H
        ),
    }


def test_the_recorded_errors_keep_the_envelope_and_the_details_the_app_reads() -> None:
    s = Seeded()
    live = {name: r.json() for name, r in _errors(s).items()}
    for name, r in _errors(s).items():
        assert r.status_code >= 400, (name, r.status_code, r.text[:200])
    envelope: dict[str, Any] = {}
    for answer in live.values():
        envelope.update({k: v for k, v in answer.items() if k != "details"})
    gone: list[str] = []
    for name in sorted(n for n in _read_by_android() if n.startswith("error_")):
        recorded = _recorded(name)
        if name in live:
            gone += _missing(recorded, live[name], name)
        else:
            top = {k: v for k, v in recorded.items() if k != "details"}
            gone += _missing(top, envelope, name)
    assert not gone, "the server no longer sends: " + ", ".join(gone)


# --- agents ------------------------------------------------------------------------------------


@pytest.fixture
def agents(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", MASTER)
    s = Server()
    yield s
    s.run(s.cache.close())


def test_the_recorded_agent_answers_have_only_fields_the_server_still_sends(
    agents: Server,
) -> None:
    agent_id = agents.agent("nmcp_plan", "Planner", managed=True)
    posted = agents.post("direct:nmcp_plan", "hello")
    c = agents.client
    group = {"name": "Launch", "members": ["nmcp_plan"]}
    made = c.post(f"{V1}/agent-groups", json=group, headers=H)
    assert made.status_code == 201, made.text[:200]
    live = {
        "agent_chat_post": posted,
        "agent_group_created": made.json(),
        "agent_chat_view": agents.view("direct:nmcp_plan"),
        "agent_chats_list": c.get(f"{UI}/agent-chats/list", headers=H).json(),
        "agent_page": c.get(f"{UI}/agents/{agent_id}/view", headers=H).json(),
        "agents_connected_keys": c.get(f"{V1}/api-keys/connected", headers=H).json(),
        "agents_rules": c.get(f"{V1}/agent-rules", headers=H).json(),
    }
    for fixture, scope in (("agents_whoami_read", "read"), ("agents_whoami_write", "write")):
        token = agents.run(ak.mint(agents.cache, label=scope, scope=scope, kind="agent")).token
        me = c.get(f"{V1}/messages/peers/me", headers={**H, "Authorization": f"Bearer {token}"})
        assert me.status_code == 200, me.text[:200]
        live[fixture] = me.json()
    gone = [field for name, answer in live.items() for field in _gone(name, answer)]
    assert not gone, "the server no longer sends: " + ", ".join(gone)


def test_the_recorded_run_answers_have_only_fields_the_server_still_sends(agents: Server) -> None:
    agent_id = agents.agent("nmcp_triage", "Triage bot", managed=True)
    c = agents.client
    made = c.post(
        f"{V1}/automations",
        json={"name": "Triage", "events": ["item.created"], "message": "See {{ item.title }}",
              "agent": {"agent_id": agent_id}, "enabled": True},
        headers=H,
    )  # fmt: skip
    assert made.status_code == 201, made.text[:200]
    assert c.post(f"{V1}/items", json={"title": "Bug"}, headers=H).status_code == 201
    agents.run(deliver_due(agents.agg, agents.agg.clock()))
    automation = c.get(f"{UI}/automations/{made.json()['id']}/view", headers=H).json()
    runs = c.get(f"{UI}/agent-runs/view", headers=H).json()
    run_id = runs["groups"][0]["runs"][0]["id"]
    live = {
        "agent_runs_view": runs,
        "automation_view": automation,
        "agent_run_view": c.get(f"{UI}/agent-runs/{run_id}/view", headers=H).json(),
    }
    started = c.post(f"{V1}/agent-runs/{run_id}/start", json={}, headers=H)
    assert started.status_code == 200, started.text[:200]
    agents.run(advance(agents.agg, agents.wake, agents.sup))
    chat_id = c.get(f"{UI}/agent-runs/{run_id}/view", headers=H).json()["run"]["chat_id"]
    live["agent_run_chat"] = agents.view(chat_id)
    assert live["agent_run_chat"]["posts"][0]["run"]["run"]["id"] == run_id
    gone = [field for name, answer in live.items() for field in _gone(name, answer)]
    assert not gone, "the server no longer sends: " + ", ".join(gone)


# --- coverage ----------------------------------------------------------------------------------


def _read_by_android() -> set[str]:
    text = "".join(p.read_text(encoding="utf-8") for p in ANDROID_TESTS.rglob("*.kt"))
    return {p.stem for p in FIXTURES.glob("*.json") if f'"{p.stem}"' in text}


def test_every_fixture_is_compared_or_has_a_reason() -> None:
    compared_text = "".join(p.read_text(encoding="utf-8") for p in COMPARING)
    names = {p.stem for p in FIXTURES.glob("*.json")}
    compared = {n for n in names if re.search(rf'"{re.escape(n)}"', compared_text)}
    read = _read_by_android()
    compared |= {n for n in read if n.startswith("error_")}
    unread = names - read - compared - set(NOT_AN_ANSWER)
    assert not unread, f"fixtures nothing reads (delete them): {sorted(unread)}"
    uncompared = read - compared - set(NOT_AN_ANSWER)
    assert not uncompared, (
        f"fixtures the app decodes that no server test compares: {sorted(uncompared)}"
    )
