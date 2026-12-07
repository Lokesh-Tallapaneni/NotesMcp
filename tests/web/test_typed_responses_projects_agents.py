"""Projects, agents, saved views, archive and small reads publish named fields (see docs)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.core.paths import UI_PREFIX
from notesmcp.web.app import create_app
from tests.web._openapi import fields, list_item, response_schema
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.fixture(scope="module")
def spec(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = client.get("/openapi.json").json()
    return out


def names(spec: dict[str, Any], path: str, method: str = "get", prefix: str = API) -> set[str]:
    return set(fields(spec, response_schema(spec, f"{prefix}{path}", method)))


def test_project_routes_name_their_fields(spec: dict[str, Any]) -> None:
    assert names(spec, "/projects/{project_id}/view", prefix=UI_PREFIX) == {
        "project",
        "counts",
        "target_at",
        "days_to_target",
        "health",
        "health_reported",
        "updates",
        "burnup",
        "blocking",
        "next_due",
        "tasks",
        "notes",
    }
    page = {"items", "next_cursor", "limit", "total"}
    assert names(spec, "/projects/{project_id}/updates") == page
    update = {"id", "project_id", "author", "body", "health", "created_at"}
    assert names(spec, "/projects/{project_id}/updates", "post") == update


def test_agent_routes_name_their_fields(spec: dict[str, Any]) -> None:
    assert names(spec, "/agents/rules") == {"rules"}
    assert names(spec, "/agents/rules", "post") == {"rules"}
    listing = response_schema(spec, f"{API}/agents/rules", "get")
    rule = fields(spec, list_item(spec, fields(spec, listing)["rules"]))
    assert set(rule) == {"rule", "label", "enabled"}
    assert names(spec, "/agents/connected-keys") == {
        "items",
        "next_cursor",
        "limit",
        "total",
        "live_now",
        "toolset",
        "changes_week",
        "pending_review",
    }
    keys = response_schema(spec, f"{API}/agents/connected-keys", "get")
    key = fields(spec, list_item(spec, fields(spec, keys)["items"]))
    assert set(key) == {
        "changes_today",
        "changes_week",
        "label",
        "prefix",
        "scope",
        "kind",
        "last_used_at",
        "status",
        "expires_at",
        "last_change",
    }


def test_saved_view_archive_and_small_routes_name_their_fields(spec: dict[str, Any]) -> None:
    assert names(spec, "/saved-views") == {"items", "next_cursor", "limit", "total"}
    assert names(spec, "/saved-views", "post") == {"id", "name", "state"}
    assert names(spec, "/saved-views/{view_id}", "delete") == set()
    assert names(spec, "/archive", "delete") == {"deleted", "skipped"}
    assert names(spec, "/archive/items", "delete") == {"deleted", "skipped"}
    assert names(spec, "/sources/sync-rules") == {
        "interval_secs",
        "background_sync",
        "archive_retention_days",
        "env_var",
    }
    assert names(spec, "/queries/assignees") == {"assignees"}
    assert names(spec, "/dates/parse") == {"date", "iso", "days_from_today"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    project = client.post(f"{API}/projects", json={"name": "P"}, headers=H).json()["id"]
    view = client.get(f"{UI_PREFIX}/projects/{project}/view", headers=H).json()
    assert view["project"]["name"] == "P" and set(view["counts"]) == {
        "done",
        "total",
        "overdue",
        "waiting",
    }
    posted = client.post(
        f"{API}/projects/{project}/updates", json={"body": "ok", "health": "on_track"}, headers=H
    ).json()
    assert set(posted) == {"id", "project_id", "author", "body", "health", "created_at"}
    listed = client.get(f"{API}/projects/{project}/updates", headers=H).json()
    assert [u["id"] for u in listed["items"]] == [posted["id"]]
    rules = client.get(f"{API}/agents/rules", headers=H).json()
    assert {r["rule"] for r in rules["rules"]} >= {"hold_deletes"}
    saved = client.post(
        f"{API}/saved-views", json={"name": "V", "state": {"q": "x"}}, headers=H
    ).json()
    assert saved["name"] == "V" and saved["state"] == {"q": "x"}
    assert client.get(f"{API}/saved-views", headers=H).json()["items"][0]["id"] == saved["id"]
    assert set(client.get(f"{API}/sources/sync-rules", headers=H).json()) == {
        "interval_secs",
        "background_sync",
        "archive_retention_days",
        "env_var",
    }
    assert client.get(f"{API}/queries/assignees", headers=H).json() == {"assignees": []}
    empty = client.get(f"{API}/dates/parse?text=", headers=H)
    assert empty.status_code == 422
    assert empty.json()["details"] == {"field": "text", "reason": "type a date"}
    parsed = client.get(f"{API}/dates/parse?text=2030-01-02", headers=H).json()
    assert set(parsed) == {"date", "iso", "days_from_today"}
    connected = client.get(f"{API}/agents/connected-keys", headers=H).json()
    assert connected["items"] == [] and connected["pending_review"] == 0
