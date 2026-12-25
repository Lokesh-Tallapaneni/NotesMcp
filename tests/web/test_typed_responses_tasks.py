"""The Tasks routes publish named fields for what they answer (docs/api-schema-gaps.md)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web._openapi import fields, list_item, map_value, resolve, response_schema
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    c = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    project = c.post("/api/v1/projects", json={"name": "P"}, headers=H).json()["id"]
    for n in range(2):
        c.post(
            "/api/v1/items",
            json={"title": f"T{n}", "is_task": True, "project_id": project, "due": "2020-01-01"},
            headers=H,
        )
    yield c


@pytest.fixture(scope="module")
def spec(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = client.get("/openapi.json").json()
    return out


def test_tasks_view_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/ui/tasks/view", "get")
    assert set(fields(spec, schema)) >= {
        "items",
        "tab_counts",
        "done_total",
        "total",
        "limit",
        "next_cursor",
        "now",
    }
    row = fields(spec, list_item(spec, fields(spec, schema)["items"]))
    assert set(row) >= {
        "id",
        "title",
        "status",
        "days_overdue",
        "due_at",
        "done",
        "assigned_to_me",
        "project_id",
        "project_name",
        "project_path",
        "source",
        "ref",
        "waiting_on",
        "holds_up",
        "tag_names",
        "priority",
        "assignee",
        "updated_at",
    }
    tabs = fields(spec, resolve(spec, fields(spec, schema)["tab_counts"]))
    assert set(tabs) == {"all", "overdue", "today", "waiting", "nodue"}


def test_tasks_by_project_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/ui/tasks/by-project", "get")
    assert set(fields(spec, schema)) == {"open_tasks", "projects", "health"}
    figures = map_value(spec, fields(spec, schema)["projects"])
    assert set(fields(spec, figures)) >= {
        "open",
        "overdue",
        "waiting",
        "dated",
        "next_due",
        "source",
    }


def test_task_statuses_are_named_entries(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/v1/queries/find-items", "get")
    assert "statuses" in fields(spec, schema)
    entry = spec["components"]["schemas"]["TaskStatusResponse"]
    assert set(entry["properties"]) == {"status", "days_overdue", "waiting_on"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    view = client.get("/api/ui/tasks/view", headers=H).json()
    assert view["items"] and set(view["items"][0]) >= {"id", "title", "status", "priority"}
    assert set(view["tab_counts"]) == {"all", "overdue", "today", "waiting", "nodue"}
    by_project = client.get("/api/ui/tasks/by-project", headers=H).json()
    figures = next(iter(by_project["projects"].values()))
    assert figures["open"] == 2 and figures["next_due"]["title"].startswith("T")
    ids = "&".join(f"ids={t['id']}" for t in view["items"])
    found = client.get(f"/api/v1/queries/find-items?{ids}&with_status=true", headers=H).json()
    assert {s["status"] for s in found["statuses"].values()} == {"overdue"}
