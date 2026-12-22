"""The graph, tree and palette routes publish named response fields (see the schema-gaps doc)."""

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
    c = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    a = c.post(f"{API}/items", json={"title": "Blocker", "is_task": True}, headers=H).json()["id"]
    b = c.post(f"{API}/items", json={"title": "Blocked", "is_task": True}, headers=H).json()["id"]
    c.post(
        f"{API}/links",
        json={"from_item_id": a, "to_item_id": b, "link_type": "blocks"},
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
        "match_below",
    }


def test_the_graph_and_map_routes_each_publish_one_shape(spec: dict[str, Any]) -> None:
    shapes = {
        path: set(fields(spec, response_schema(spec, path, "get")))
        for path in (f"{UI_PREFIX}/graph", f"{UI_PREFIX}/map", f"{UI_PREFIX}/map/clusters")
    }
    assert shapes == {
        f"{UI_PREFIX}/graph": {"items", "blocks", "next_cursor", "limit", "total"},
        f"{UI_PREFIX}/map": {"view", "nodes", "blocks", "total"},
        f"{UI_PREFIX}/map/clusters": {"view", "total", "threshold", "clusters"},
    }


def test_the_palette_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, f"{UI_PREFIX}/palette", "get")
    assert set(fields(spec, schema)) == {"items"}
    entry = fields(spec, list_item(spec, fields(spec, schema)["items"]))
    assert set(entry) == {"kind", "label", "sub", "href", "id", "action", "group"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    graph = client.get(f"{UI_PREFIX}/graph", headers=H).json()
    assert set(graph) == {"items", "blocks", "next_cursor", "limit", "total"}
    assert len(graph["blocks"]) == 1
    mapped = client.get(f"{UI_PREFIX}/map", headers=H).json()
    assert set(mapped) == {"view", "nodes", "blocks", "total"} and mapped["total"] == 2
    clusters = client.get(f"{UI_PREFIX}/map/clusters", headers=H).json()
    assert set(clusters) == {"view", "total", "threshold", "clusters"}
    tree = client.get(f"{UI_PREFIX}/tree?loose=true", headers=H).json()
    assert [n["title"] for n in tree["items"]] == ["Blocked", "Blocker"]
    items = client.get(f"{UI_PREFIX}/palette?q=Block", headers=H).json()["items"]
    assert any(i["kind"] == "item" and "id" in i for i in items)
    assert all(set(i) <= {"kind", "label", "sub", "href", "id", "action", "group"} for i in items)
