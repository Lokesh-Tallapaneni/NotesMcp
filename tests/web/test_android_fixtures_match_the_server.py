"""The answers the Android app is written against still have the field names the server sends.

``android/fixtures`` holds recorded server answers that the app's unit tests decode. Each one below
is matched with the live route that produced it: every field the recorded answer has must still be
in the live answer (top level, and the rows of a list when both sides have rows). A server rename
such as ``title`` to ``item_title`` therefore fails here, not on a phone. Fields a route leaves out
when empty are listed in ``OPTIONAL``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

FIXTURES = Path(__file__).resolve().parents[2] / "android" / "fixtures"
H = {"X-Requested-With": "NotesMCP"}

# (fixture, route): the live route that answers what the fixture recorded.
CASES = [
    ("today_view", "/api/ui/today/view"),
    ("tasks_view", "/api/ui/tasks/view"),
    ("nav_counts", "/api/ui/nav/counts"),
    ("sources", "/api/v1/sources"),
    ("projects_list", "/api/v1/projects"),
    ("tags_list", "/api/v1/tags"),
    ("saved_views", "/api/v1/saved-views?scope=tasks"),
    ("queries_stats", "/api/v1/queries/stats"),
    ("find_items_page1_limit5", "/api/v1/queries/find-items?limit=5"),
    ("search_no_hits", "/api/v1/queries/search?q=zzzqqx&remote=off"),
    ("inbox_changes", "/api/v1/changes?review=pending"),
    ("activity_feed", "/api/v1/changes?days=30"),
    ("settings_appearance", "/api/v1/settings/appearance"),
    ("settings_phone_tabs", "/api/v1/settings/phone-tabs"),
    ("agents_view", "/api/ui/agents/view"),
    ("agent_groups_view", "/api/ui/agent-groups/view"),
    ("agent_conversation_limits", "/api/v1/agents/limits"),
    ("agent_sessions_form", "/api/v1/agents"),
]

# Fields whose keys are data (dates, ids, status words, changed field names), not fixed field names.
MAPS = {
    "counts",
    "totals",
    "diff",
    "created_per_day",
    "done_per_day",
    "by_project",
    "by_source",
    "by_status",
    "by_tag",
    "priorities",
}
# Fields a route only sends when it has something to say.
OPTIONAL = {
    "next_cursor",
    "total",
    "error",
    "last_error",
    "warnings",
    "snippet",
    "did_you_mean",
    "did_you_mean_count",
}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    c = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    project = c.post("/api/v1/projects", json={"name": "Seed"}, headers=H).json()["id"]
    for n in range(3):
        c.post(
            "/api/v1/items",
            json={"title": f"Task {n}", "is_task": True, "project_id": project, "tags": ["t"]},
            headers=H,
        )
    note = c.post("/api/v1/items", json={"title": "Note"}, headers=H).json()["id"]
    c.patch(f"/api/v1/items/{note}", json={"pinned": True}, headers=H)
    yield c


def _missing(recorded: Any, live: Any, where: str) -> list[str]:
    out: list[str] = []
    if isinstance(recorded, dict) and isinstance(live, dict):
        for key, value in recorded.items():
            if key in MAPS:
                continue
            if key not in live:
                if key not in OPTIONAL:
                    out.append(f"{where}.{key}")
                continue
            out += _missing(value, live[key], f"{where}.{key}")
    elif isinstance(recorded, list) and isinstance(live, list) and recorded and live:
        merged: dict[str, Any] = {}
        for row in live:
            if isinstance(row, dict):
                merged.update(row)
        if isinstance(recorded[0], dict) and merged:
            out += _missing(recorded[0], merged, f"{where}[]")
    return out


@pytest.mark.parametrize(("fixture", "route"), CASES, ids=[c[0] for c in CASES])
def test_the_recorded_answer_has_only_fields_the_server_still_sends(
    client: TestClient, fixture: str, route: str
) -> None:
    recorded = json.loads((FIXTURES / f"{fixture}.json").read_text(encoding="utf-8"))
    r = client.get(route, headers=H)
    assert r.status_code == 200, r.text[:200]
    gone = _missing(recorded, r.json(), fixture)
    assert not gone, "the server no longer sends: " + ", ".join(gone)


# A record type with the kinds that carry their own settings (currency, precision).
DEAL_TYPE = {
    "name": "Deal",
    "purpose": "Sales deals",
    "fields": [
        {"name": "name", "kind": "text", "required": True},
        {"name": "closes", "kind": "datetime"},
        {"name": "site", "kind": "url"},
        {"name": "contact", "kind": "email"},
        {"name": "price", "kind": "money", "currency": "EUR", "minimum": 0},
        {"name": "any_price", "kind": "money"},
        {"name": "share", "kind": "percent", "precision": 1},
    ],
}


def test_the_recorded_record_type_has_only_fields_the_server_still_sends(
    client: TestClient,
) -> None:
    project = client.get("/api/v1/projects", headers=H).json()["items"][0]["id"]
    made = client.post(
        "/api/v1/record-types", json={"project_id": project, "definition": DEAL_TYPE}, headers=H
    )
    assert made.status_code in (200, 201), made.text[:200]
    r = client.get(f"/api/v1/projects/{project}/record-types/Deal", headers=H)
    assert r.status_code == 200, r.text[:200]
    recorded = json.loads((FIXTURES / "record_type_deal.json").read_text(encoding="utf-8"))
    gone = _missing(recorded, r.json(), "record_type_deal")
    assert not gone, "the server no longer sends: " + ", ".join(gone)


def test_the_recorded_record_views_have_only_fields_the_server_still_sends(
    client: TestClient,
) -> None:
    project = client.get("/api/v1/projects", headers=H).json()["items"][0]["id"]
    # The client is shared by the module, so this type has its own name beside the Deal above.
    definition = {**DEAL_TYPE, "name": "Deal views"}
    made = client.post(
        "/api/v1/record-types", json={"project_id": project, "definition": definition}, headers=H
    )
    assert made.status_code in (200, 201), made.text[:200]
    scope = "record_type:" + made.json()["id"]
    recorded = json.loads((FIXTURES / "saved_views_record.json").read_text(encoding="utf-8"))
    view = recorded["items"][0]
    saved = client.post(
        "/api/v1/saved-views",
        json={"scope": scope, "name": view["name"], "state": view["state"]},
        headers=H,
    )
    assert saved.status_code == 201, saved.text[:200]
    r = client.get(f"/api/v1/saved-views?scope={scope}", headers=H)
    assert r.status_code == 200, r.text[:200]
    gone = _missing(recorded, r.json(), "saved_views_record")
    assert not gone, "the server no longer sends: " + ", ".join(gone)


# A report-mode type keeps records that break its rules, so finds and writes report them.
PIPELINE = {
    "name": "pipeline_deal",
    "mode": "report",
    "fields": [
        {"name": "name", "kind": "text", "required": True},
        {"name": "stage", "kind": "enum", "options": ["new", "won"], "required": True},
    ],
}


def test_the_recorded_rule_breaks_have_only_fields_the_server_still_sends(
    client: TestClient,
) -> None:
    project = client.get("/api/v1/projects", headers=H).json()["items"][0]["id"]
    made = client.post(
        "/api/v1/record-types", json={"project_id": project, "definition": PIPELINE}, headers=H
    )
    assert made.status_code in (200, 201), made.text[:200]
    written = client.post(
        "/api/v1/records",
        json={
            "project_id": project,
            "type_name": "pipeline_deal",
            "values": {"name": "Echo", "stage": "maybe"},
        },
        headers=H,
    )
    assert written.status_code in (200, 201), written.text[:200]
    recorded = json.loads((FIXTURES / "record_write_violations.json").read_text(encoding="utf-8"))
    gone = _missing(recorded, written.json(), "record_write_violations")

    found = client.post(
        "/api/v1/records/find",
        json={"project_id": project, "type_name": "pipeline_deal", "include": ["violations"]},
        headers=H,
    )
    assert found.status_code == 200, found.text[:200]
    recorded = json.loads((FIXTURES / "records_find_violations.json").read_text(encoding="utf-8"))
    live = found.json()
    # The violations are keyed by record id: compare one record's errors with one live record's.
    gone += _missing(
        {k: v for k, v in recorded.items() if k != "violations"}, live, "records_find_violations"
    )
    gone += _missing(
        next(iter(recorded["violations"].values())),
        next(iter(live["violations"].values())),
        "records_find_violations.violations{}",
    )
    assert not gone, "the server no longer sends: " + ", ".join(gone)


BOARD_TYPE = {**PIPELINE, "name": "board_deal"}


def test_the_recorded_board_has_only_fields_the_server_still_sends(client: TestClient) -> None:
    project = client.get("/api/v1/projects", headers=H).json()["items"][0]["id"]
    made = client.post(
        "/api/v1/record-types", json={"project_id": project, "definition": BOARD_TYPE}, headers=H
    )
    assert made.status_code in (200, 201), made.text[:200]
    for values in ({"name": "Acme", "stage": "new"}, {"name": "Dune", "stage": "lost"}):
        client.post(
            "/api/v1/records",
            json={"project_id": project, "type_name": "board_deal", "values": values},
            headers=H,
        )
    r = client.post(
        "/api/ui/records/board",
        json={
            "project_id": project,
            "type_name": "board_deal",
            "field": "stage",
            "fields": ["name", "stage", "updated_at"],
        },
        headers=H,
    )
    assert r.status_code == 200, r.text[:200]
    recorded = json.loads((FIXTURES / "record_board.json").read_text(encoding="utf-8"))
    live = r.json()
    # Columns differ in what they hold; compare one filled column with one live filled column.
    gone = _missing({**recorded, "columns": []}, live, "record_board")
    filled = [c for c in live["columns"] if c["items"]]
    gone += _missing(recorded["columns"][0], filled[0], "record_board.columns[]")
    assert not gone, "the server no longer sends: " + ", ".join(gone)


def test_the_recorded_map_has_only_fields_the_server_still_sends(client: TestClient) -> None:
    # The Map lists only items on a dependency edge, so it needs one to answer with nodes.
    ids = [
        client.post("/api/v1/items", json={"title": t, "is_task": True}, headers=H).json()["id"]
        for t in ("Blocker", "Blocked")
    ]
    made = client.post(
        "/api/v1/links",
        json={"from_item_id": ids[0], "to_item_id": ids[1], "link_type": "blocks"},
        headers=H,
    )
    assert made.status_code in (200, 201), made.text[:200]
    r = client.get("/api/ui/map", headers=H)
    assert r.status_code == 200 and r.json()["nodes"], r.text[:200]
    recorded = json.loads((FIXTURES / "map.json").read_text(encoding="utf-8"))
    gone = _missing(recorded, r.json(), "map")
    assert not gone, "the server no longer sends: " + ", ".join(gone)


def test_the_recorded_project_figures_have_only_fields_the_server_still_sends(
    client: TestClient,
) -> None:
    project = client.post("/api/v1/projects", json={"name": "Dated"}, headers=H).json()["id"]
    client.post(
        "/api/v1/items",
        json={"title": "Late", "is_task": True, "project_id": project, "due": "2020-01-02"},
        headers=H,
    )
    live = client.get("/api/ui/tasks/by-project", headers=H).json()
    recorded = json.loads((FIXTURES / "tasks_by_project.json").read_text(encoding="utf-8"))
    # "projects" and "health" are keyed by project id; one recorded project is held against Dated.
    one = next(iter(recorded["projects"].values()))
    assert one["next_due"] is not None
    gone = _missing({**recorded, "projects": {}, "health": {}}, live, "tasks_by_project")
    gone += _missing(one, live["projects"][project], "tasks_by_project.projects[]")
    assert not gone, "the server no longer sends: " + ", ".join(gone)


def test_the_check_catches_a_renamed_field_at_any_depth() -> None:
    recorded = {"title": "x", "rows": [{"a": 1, "b": 2}], "totals": {"gone": 1}}
    live = {"item_title": "x", "rows": [{"a": 1}], "totals": {}}
    assert _missing(recorded, live, "r") == ["r.title", "r.rows[].b"]
