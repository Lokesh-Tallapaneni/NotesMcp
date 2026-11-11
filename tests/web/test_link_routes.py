"""Tests for the canonical /api/links (JSON) operation surface.

Item-scoped shim routes (/api/items/{id}/links[/remove]) were retired —
the item.html page now hits /api/links directly via JSON fetch, and MCP
clients + agents were always on /api/links. Same operation, one surface.
"""

from __future__ import annotations

from veloce import TestClient


def _add_item(client: TestClient, title: str) -> str:
    r = client.post("/api/items", json={"title": title})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_post_add_link_returns_ok(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B")
    r = client.post(
        "/api/links",
        json={"from_item_id": a, "to_item_id": b, "link_type": "related_to"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["from_item_id"] == a and body["to_item_id"] == b


def test_post_remove_link_returns_ok(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B")
    client.post(
        "/api/links",
        json={"from_item_id": a, "to_item_id": b, "link_type": "implements"},
    )
    r = client.post(
        "/api/links/remove",
        json={"from_item_id": a, "to_item_id": b, "link_type": "implements"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["removed"] is True


def test_item_page_renders_links_section_when_present(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B-target-title")
    client.post(
        "/api/links",
        json={"from_item_id": a, "to_item_id": b, "link_type": "references"},
    )
    assert client.get(f"/item/{a}").status_code == 200
    links = client.get(f"/api/items/{a}/view").json()["links"]
    assert [link["item_title"] for link in links["outgoing"]] == ["B-target-title"]
    assert links["outgoing"][0]["link_type"] == "references"
