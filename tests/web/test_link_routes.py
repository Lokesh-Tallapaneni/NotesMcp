"""Links are a resource: ``POST /links`` adds one, ``DELETE /links`` removes it.

The web page reads links with GET /api/ui/items/{id}/view.
"""

from __future__ import annotations

from veloce import TestClient


def _add_item(client: TestClient, title: str) -> str:
    r = client.post("/api/v1/items", json={"title": title})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_adding_a_link_answers_201_with_the_link(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B")
    r = client.post(
        "/api/v1/links",
        json={"from_item_id": a, "to_item_id": b, "link_type": "related_to"},
    )
    assert r.status_code == 201, r.text
    assert r.json() == {
        "from_item_id": a,
        "from_record_id": None,
        "to_item_id": b,
        "link_type": "related_to",
    }


def test_deleting_a_link_answers_204(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B")
    client.post(
        "/api/v1/links",
        json={"from_item_id": a, "to_item_id": b, "link_type": "implements"},
    )
    r = client.delete(f"/api/v1/links?from_item_id={a}&to_item_id={b}&link_type=implements")
    assert r.status_code == 204, r.text


def test_item_page_renders_links_section_when_present(client: TestClient) -> None:
    a = _add_item(client, "A")
    b = _add_item(client, "B-target-title")
    client.post(
        "/api/v1/links",
        json={"from_item_id": a, "to_item_id": b, "link_type": "references"},
    )
    assert client.get(f"/item/{a}").status_code == 200
    links = client.get(f"/api/ui/items/{a}/view").json()["links"]
    assert [link["item_title"] for link in links["outgoing"]] == ["B-target-title"]
    assert links["outgoing"][0]["link_type"] == "references"
