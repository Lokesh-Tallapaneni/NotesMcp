from veloce import TestClient

HEADERS = {"X-Requested-With": "NotesMCP"}


def _add(client: TestClient, title: str) -> str:
    r = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=HEADERS)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def test_update_item_sets_and_clears_parent(client: TestClient) -> None:
    epic = _add(client, "epic")
    child = _add(client, "child")
    r = client.patch(f"/api/v1/items/{child}", json={"parent_id": epic}, headers=HEADERS)
    assert r.status_code == 200, r.text
    assert r.json()["parent_id"] == epic
    r = client.patch(f"/api/v1/items/{child}", json={"parent_id": None}, headers=HEADERS)
    assert r.json()["parent_id"] is None


def test_update_item_rejects_parent_cycle(client: TestClient) -> None:
    a = _add(client, "a")
    b = _add(client, "b")
    client.patch(f"/api/v1/items/{b}", json={"parent_id": a}, headers=HEADERS)
    r = client.patch(f"/api/v1/items/{a}", json={"parent_id": b}, headers=HEADERS)
    assert r.status_code >= 400


def test_relationships_route_explains_why_blocked(client: TestClient) -> None:
    root = _add(client, "root cause")
    target = _add(client, "target")
    epic = _add(client, "epic")
    client.patch(f"/api/v1/items/{target}", json={"parent_id": epic}, headers=HEADERS)
    r = client.post(
        "/api/v1/links",
        json={"from_item_id": root, "to_item_id": target, "link_type": "blocks"},
        headers=HEADERS,
    )
    assert r.status_code == 201, r.text
    rels = client.get(f"/api/v1/items/{target}").json()["relationships"]
    assert rels["is_blocked"] is True
    assert [n["title"] for n in rels["waits_on"]] == ["root cause"]
    assert [n["title"] for n in rels["root_blockers"]] == ["root cause"]
    assert [n["title"] for n in rels["ancestors"]] == ["epic"]
    detail = client.get(f"/api/v1/items/{target}").json()
    assert detail["relationships"]["is_blocked"] is True
    parent_view = client.get(f"/api/v1/items/{epic}").json()["relationships"]
    assert [c["title"] for c in parent_view["children"]] == ["target"]
    assert parent_view["progress_total"] == 1


def test_relationships_unknown_item_is_404(client: TestClient) -> None:
    assert client.get("/api/v1/items/does-not-exist").status_code == 404


def test_relationships_have_no_route_of_their_own(client: TestClient) -> None:
    # get_item answers them; the separate route is gone.
    made = client.post("/api/v1/items", json={"title": "x", "is_task": True}).json()["id"]
    assert client.get(f"/api/v1/items/{made}/relationships").status_code in (404, 405)
