"""The Tasks routes publish named fields for what they answer (``docs/api-schema-gaps.md``, tasks)."""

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
    project = c.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "P"}, headers=H
    ).json()["id"]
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
    schema = response_schema(spec, "/api/v1/tasks/view", "get")
    assert set(fields(spec, schema)) >= {
        "tasks",
        "counts",
        "tab_counts",
        "done_total",
        "total",
        "next_offset",
        "truncated",
        "now",
    }
    row = fields(spec, list_item(spec, fields(spec, schema)["tasks"]))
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
    schema = response_schema(spec, "/api/v1/tasks/by-project", "get")
    assert set(fields(spec, schema)) == {"open_tasks", "projects"}
    figures = map_value(spec, fields(spec, schema)["projects"])
    assert set(fields(spec, figures)) >= {
        "open",
        "overdue",
        "waiting",
        "dated",
        "next_due",
        "source",
    }


def test_task_statuses_is_a_map_of_named_entries(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/v1/tasks/statuses", "get")
    entry = map_value(spec, schema)
    assert set(fields(spec, entry)) == {"status", "days_overdue", "waiting_on"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    view = client.get("/api/v1/tasks/view", headers=H).json()
    assert view["tasks"] and set(view["tasks"][0]) >= {"id", "title", "status", "priority"}
    assert set(view["tab_counts"]) == {"all", "overdue", "today", "waiting", "nodue"}
    by_project = client.get("/api/v1/tasks/by-project", headers=H).json()
    figures = next(iter(by_project["projects"].values()))
    assert figures["open"] == 2 and figures["next_due"]["title"].startswith("T")
    ids = ",".join(t["id"] for t in view["tasks"])
    statuses = client.get(f"/api/v1/tasks/statuses?ids={ids}", headers=H).json()
    assert {s["status"] for s in statuses.values()} == {"overdue"}
