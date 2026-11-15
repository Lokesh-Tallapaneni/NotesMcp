"""GET /api/v1/export: one JSON download of the workspace, without stored source payloads."""

from __future__ import annotations

import asyncio
import json

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, **extra: object) -> str:  # noqa: F811
    return str(client.post("/api/v1/items", json={"title": title, **extra}, headers=H).json()["id"])


def test_the_export_is_a_json_download_with_every_item_including_archived(
    client: TestClient,  # noqa: F811
) -> None:
    keep = _make(client, "Keep me", tags=["ops"])
    gone = _make(client, "Archive me")
    client.post(f"/api/v1/items/{gone}/archive", headers=H)
    client.post("/api/v1/tags/create", json={"name": "unused"}, headers=H)
    r = client.get("/api/v1/export", headers=H)
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith('attachment; filename="notesmcp-export-')
    body = json.loads(r.body)
    titles = {i["title"] for i in body["items"]}
    assert titles == {"Keep me", "Archive me"} and keep != gone
    assert {t["name"] for t in body["tags"]} >= {"ops", "unused"}
    assert set(body) >= {"exported_at", "items", "projects", "tags", "dependencies", "pinned"}


def test_pins_and_dependencies_are_included(client: TestClient) -> None:  # noqa: F811
    a = _make(client, "Blocker", is_task=True)
    b = _make(client, "Blocked", is_task=True)
    client.post(f"/api/v1/items/{a}/pin", json={}, headers=H)
    client.post("/api/v1/dependencies/add", json={"blocker_id": a, "blocked_id": b}, headers=H)
    body = json.loads(client.get("/api/v1/export", headers=H).body)
    assert body["pinned"] == [a]
    assert [a, b] in body["dependencies"]


def test_stored_source_payloads_are_not_exported(client: TestClient) -> None:  # noqa: F811
    _make(client, "Plain")
    body = json.loads(client.get("/api/v1/export", headers=H).body)
    assert all("raw_payload" not in row for row in body["items"])


def test_a_bogus_key_cannot_export(client: TestClient) -> None:  # noqa: F811
    _make(client, "Private")
    r = client.get("/api/v1/export", headers={**H, "Authorization": "Bearer not-a-real-key"})
    assert r.status_code in {401, 403}


def test_a_read_key_can_export(client: TestClient) -> None:  # noqa: F811
    _make(client, "Readable")
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    r = client.get("/api/v1/export", headers={**H, "Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_each_exported_item_lists_the_tags_it_carries(client: TestClient) -> None:  # noqa: F811
    tagged = _make(client, "Tagged", tags=["ops", "urgent"])
    plain = _make(client, "Plain")
    body = json.loads(client.get("/api/v1/export", headers=H).body)
    names = {t["id"]: t["name"] for t in body["tags"]}
    by_id = {i["id"]: i for i in body["items"]}
    assert sorted(names[t] for t in by_id[tagged]["tag_ids"]) == ["ops", "urgent"]
    assert by_id[plain]["tag_ids"] == []


def test_an_exported_tag_id_always_names_an_exported_tag(client: TestClient) -> None:  # noqa: F811
    _make(client, "One", tags=["a", "b"])
    _make(client, "Two", tags=["b"])
    body = json.loads(client.get("/api/v1/export", headers=H).body)
    known = {t["id"] for t in body["tags"]}
    assert all(set(i["tag_ids"]) <= known for i in body["items"])
