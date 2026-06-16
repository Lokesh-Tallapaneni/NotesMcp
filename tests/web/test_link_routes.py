from __future__ import annotations

from veloce import TestClient


def _add_item(client: TestClient, title: str) -> str:
    r = client.post("/api/items", json={"title": title})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_post_add_link_redirects_to_item(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B")
    r = client.post(
        f"/api/items/{a}/links",
        data={"to_item_id": b, "link_type": "related_to"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == f"/item/{a}"


def test_post_remove_link_redirects_to_item(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B")
    client.post(
        f"/api/items/{a}/links",
        data={"to_item_id": b, "link_type": "implements"},
        follow_redirects=False,
    )
    r = client.post(
        f"/api/items/{a}/links/remove",
        data={"to_item_id": b, "link_type": "implements"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == f"/item/{a}"


def test_item_page_renders_links_section_when_present(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B-target-title")
    client.post(
        f"/api/items/{a}/links",
        data={"to_item_id": b, "link_type": "references"},
        follow_redirects=False,
    )
    r = client.get(f"/item/{a}")
    assert r.status_code == 200
    assert "related items" in r.text.lower()
    assert "B-target-title" in r.text
    assert "references" in r.text
