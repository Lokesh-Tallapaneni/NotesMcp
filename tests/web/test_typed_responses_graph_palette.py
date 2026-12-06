"""The graph, tree and palette routes publish named response fields (see the schema-gaps doc)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.core.paths import UI_PREFIX
from notesmcp.web.app import create_app
from tests.web._openapi import fields, list_item, resolve, response_schema
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    c = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    a = c.post(f"{API}/items", json={"title": "Blocker", "is_task": True}, headers=H).json()["id"]
    b = c.post(f"{API}/items", json={"title": "Blocked", "is_task": True}, headers=H).json()["id"]
    c.post(
        f"{API}/dependencies",
        json={"blocker_id": a, "blocked_id": b},
        headers=H,
    )
    yield c


@pytest.fixture(scope="module")
def spec(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = client.get("/openapi.json").json()
    return out


def test_the_tree_level_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, f"{UI_PREFIX}/tree", "get")
    assert set(fields(spec, schema)) == {
        "parent_id",
        "loose",
        "total",
        "limit",
        "next_cursor",
        "loose_total",
        "items",
    }
    node = fields(spec, list_item(spec, fields(spec, schema)["items"]))
    assert set(node) == {
        "id",
        "title",
        "status",
        "is_task",
        "due_at",
        "days_overdue",
        "source",
        "ref",
        "children",
        "done_below",
        "total_below",
        "waits_on",
        "holds_up",
        "waits_on_count",
        "holds_up_count",
    }


def test_the_graph_publishes_its_three_shapes(spec: dict[str, Any]) -> None:
    op = spec["paths"][f"{API}/graph"]["get"]["responses"]["200"]
    schema = op["content"]["application/json"]["schema"]
    shapes = [set(fields(spec, resolve(spec, s))) for s in schema["oneOf"]]
    assert {"items", "blocks", "next_cursor", "limit", "total"} in shapes
    assert {"view", "nodes", "blocks", "total"} in shapes
    assert {"view", "total", "threshold", "clusters"} in shapes


def test_the_palette_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, f"{UI_PREFIX}/palette", "get")
    assert set(fields(spec, schema)) == {"items"}
    entry = fields(spec, list_item(spec, fields(spec, schema)["items"]))
    assert set(entry) == {"kind", "label", "sub", "href", "id", "action", "group"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    graph = client.get(f"{API}/graph", headers=H).json()
    assert set(graph) == {"items", "blocks", "next_cursor", "limit", "total"}
    assert len(graph["blocks"]) == 1
    mapped = client.get(f"{API}/graph?view=map", headers=H).json()
    assert set(mapped) == {"view", "nodes", "blocks", "total"} and mapped["total"] == 2
    clusters = client.get(f"{API}/graph?clusters=1", headers=H).json()
    assert set(clusters) == {"view", "total", "threshold", "clusters"}
    tree = client.get(f"{UI_PREFIX}/tree?loose=true", headers=H).json()
    assert [n["title"] for n in tree["items"]] == ["Blocked", "Blocker"]
    items = client.get(f"{UI_PREFIX}/palette?q=Block", headers=H).json()["items"]
    assert any(i["kind"] == "item" and "id" in i for i in items)
    assert all(set(i) <= {"kind", "label", "sub", "href", "id", "action", "group"} for i in items)
