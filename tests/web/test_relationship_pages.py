import json
import re
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.core.relationships import Graph, Node
from notesmcp.web.relationship_views import build_map_data, build_tree_view

HEADERS = {"X-Requested-With": "NotesMCP"}
NOW = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)


def _add(client: TestClient, title: str, **extra: object) -> str:
    r = client.post("/api/items", json={"title": title, "is_task": True, **extra}, headers=HEADERS)
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


def test_tree_view_nests_groups_standalone_and_filters_attention() -> None:
    late = NOW - timedelta(days=2)
    graph = Graph.build(
        [
            Node("e", "Epic"),
            Node("a", "A", parent_id="e", due_at=late),
            Node("b", "B", parent_id="e", done=True),
            Node("solo", "Solo"),
        ],
        [],
    )
    view = build_tree_view(graph, now=NOW)
    assert [r.node.id for r in view.roots] == ["e"]
    assert [c.node.id for c in view.roots[0].children] == ["a", "b"]
    assert [r.node.id for r in view.standalone] == ["solo"]
    assert view.roots[0].progress.total == 2 and view.roots[0].progress.done == 1
    attention = build_tree_view(graph, now=NOW, attention_only=True)
    assert [c.node.id for c in attention.roots[0].children] == ["a"]
    assert attention.standalone == []


def test_tree_view_surfaces_items_in_a_parent_cycle() -> None:
    graph = Graph.build([Node("a", "A", parent_id="b"), Node("b", "B", parent_id="a")], [])
    view = build_tree_view(graph, now=NOW)
    seen = {r.node.id for r in [*view.roots, *view.standalone]}
    assert "a" in seen


def test_map_data_collapses_large_parents_and_traces() -> None:
    kids = [Node(f"k{i:02d}", parent_id="p") for i in range(13)]
    graph = Graph.build([Node("p", "Parent"), *kids, Node("x", "X")], [("k00", "x")])
    data = build_map_data(graph, now=NOW)
    assert data.collapsed == ["p"]
    assert data.downstream["k00"] == ["x"] and data.upstream["x"] == ["k00"]
    assert data.blocks == [["k00", "x"]]


def test_tree_page_renders_hierarchy(client: TestClient) -> None:
    epic = _add(client, "Big epic")
    child = _add(client, "Small child")
    client.patch(f"/api/items/{child}", json={"parent_id": epic}, headers=HEADERS)
    page = client.get("/tree").text
    assert "Big epic" in page and "Small child" in page
    assert 'aria-expanded="true"' in page
    assert "0/1" in page


def test_tree_page_attention_filter_and_empty_state(client: TestClient) -> None:
    assert "No items yet" in client.get("/tree").text
    _add(client, "Fine")
    assert "Nothing needs attention" in client.get("/tree?filter=attention").text


def test_map_page_embeds_graph_data_safely(client: TestClient) -> None:
    root = _add(client, "Blocker </script><b>x")
    target = _add(client, "Target")
    client.post(
        "/api/add-dependency", json={"blocker_id": root, "blocked_id": target}, headers=HEADERS
    )
    page = client.get("/map").text
    match = re.search(r'<script type="application/json" id="map-data">(.*?)</script>', page, re.S)
    assert match is not None
    data = json.loads(match.group(1))
    assert [n["title"] for n in data["nodes"] if n["id"] == root] == ["Blocker </script><b>x"]
    assert data["blocks"] == [[root, target]]
    assert "Longest wait: 2 items" in page


def test_topbar_links_tree_and_map(client: TestClient) -> None:
    page = client.get("/tree").text
    assert 'href="/tree"' in page and 'href="/map"' in page


def test_dashboard_leads_with_focus_and_explains_what_is_stuck(client: TestClient) -> None:
    root = _add(client, "Root blocker")
    stuck = _add(client, "Stuck item")
    client.post(
        "/api/add-dependency", json={"blocker_id": root, "blocked_id": stuck}, headers=HEADERS
    )
    page = client.get("/dashboard").text
    assert "What is stuck" in page and "Longest wait, 2 items in a row" in page
    assert 'bucket-name">Blocked<' in page and "Stuck item" in page
    assert page.index('data-section="backlog"') < page.index("kpi-strip")
