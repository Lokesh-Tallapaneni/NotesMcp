"""The Today and nav routes publish named response fields (docs/api-schema-gaps.md)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web._openapi import fields, list_item, response_schema
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}

TODAY_FIELDS = {
    "date",
    "act_now",
    "overdue_total",
    "overdue_hidden",
    "planned",
    "planned_evening",
    "holding_up",
    "rest_of_week",
    "week",
    "by_project",
    "created_per_day",
    "done_per_day",
    "recent",
    "back_from_snooze",
    "pinned_notes",
}
NAV_FIELDS = {
    "review",
    "inbox",
    "tasks",
    "notes",
    "today",
    "sources",
    "sources_attention",
    "agents",
    "timezone",
    "timezone_source",
    "projects",
    "pages_in_use",
}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    c = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    c.post("/api/v1/items", json={"title": "Late", "is_task": True, "due": "2020-01-01"}, headers=H)
    note = c.post("/api/v1/items", json={"title": "Note"}, headers=H).json()["id"]
    c.patch(f"/api/v1/items/{note}", json={"pinned": True}, headers=H)
    yield c


@pytest.fixture(scope="module")
def spec(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = client.get("/openapi.json").json()
    return out


def test_today_view_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/ui/today/view", "get")
    assert set(fields(spec, schema)) == TODAY_FIELDS
    assert "plan" in fields(spec, list_item(spec, fields(spec, schema)["planned"]))
    week = fields(spec, fields(spec, schema)["week"])
    assert set(week) == {"done", "done_last_week", "done_unreviewed", "overdue", "open"}
    assert set(fields(spec, list_item(spec, fields(spec, schema)["recent"]))) == {
        "kind",
        "item_id",
        "item_title",
        "at",
    }


def test_close_the_day_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/ui/today/close", "get")
    assert set(fields(spec, schema)) == {"date", "done", "slipped", "slipped_total", "tomorrow"}
    slipped = fields(spec, list_item(spec, fields(spec, schema)["slipped"]))
    assert set(slipped) == {"id", "title", "due_at", "deadline", "plan"}


def test_nav_routes_name_their_fields(spec: dict[str, Any]) -> None:
    counts = response_schema(spec, "/api/ui/nav/counts", "get")
    assert set(fields(spec, counts)) == NAV_FIELDS
    source = fields(spec, list_item(spec, fields(spec, counts)["sources"]))
    assert set(source) == {
        "name",
        "state",
        "last_sync_age_secs",
        "is_remote",
        "title",
        "short_code",
        "hide_ref",
    }
    about = response_schema(spec, "/api/ui/nav/about", "get")
    assert set(fields(spec, about)) == {"release", "notes"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    today = client.get("/api/ui/today/view", headers=H).json()
    assert set(today) == TODAY_FIELDS
    assert [t["title"] for t in today["act_now"]] == ["Late"]
    assert [n["title"] for n in today["pinned_notes"]] == ["Note"]
    assert set(client.get("/api/ui/nav/counts", headers=H).json()) == NAV_FIELDS
    close = client.get("/api/ui/today/close", headers=H).json()
    assert set(close) == {"date", "done", "slipped", "slipped_total", "tomorrow"}
    assert [s["title"] for s in close["slipped"]] == ["Late"]
    assert set(client.get("/api/ui/nav/about", headers=H).json()) == {"release", "notes"}
