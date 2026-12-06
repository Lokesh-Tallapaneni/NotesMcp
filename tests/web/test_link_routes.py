"""Tests for the one link route, /api/v1/links/manage (add and remove by action).

Item-scoped shim routes (/api/v1/items/{id}/links[/remove]) were retired —
the Android app and MCP clients use it; the web page reads links with
GET /api/v1/items/{id}/view. Add and remove are one route, by action.
"""

from __future__ import annotations

from veloce import TestClient


def _add_item(client: TestClient, title: str) -> str:
    r = client.post("/api/v1/items", json={"title": title})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_post_add_link_returns_ok(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B")
    r = client.post(
        "/api/v1/links/manage",
        json={"action": "add", "from_item_id": a, "to_item_id": b, "link_type": "related_to"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["from_item_id"] == a and body["to_item_id"] == b


def test_post_remove_link_returns_ok(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B")
    client.post(
        "/api/v1/links/manage",
        json={"action": "add", "from_item_id": a, "to_item_id": b, "link_type": "implements"},
    )
    r = client.post(
        "/api/v1/links/manage",
        json={"action": "remove", "from_item_id": a, "to_item_id": b, "link_type": "implements"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["removed"] is True


def test_item_page_renders_links_section_when_present(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B-target-title")
    client.post(
        "/api/v1/links/manage",
        json={"action": "add", "from_item_id": a, "to_item_id": b, "link_type": "references"},
    )
    assert client.get(f"/item/{a}").status_code == 200
    links = client.get(f"/api/v1/items/{a}/view").json()["links"]
    assert [link["item_title"] for link in links["outgoing"]] == ["B-target-title"]
    assert links["outgoing"][0]["link_type"] == "references"
