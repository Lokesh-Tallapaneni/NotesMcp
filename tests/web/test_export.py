"""GET /api/v1/export: one JSON download of the workspace, without stored source payloads."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import pytest
from veloce import TestClient

from notesmcp.cache.unified import UnifiedCache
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
    client.patch(f"/api/v1/items/{gone}", json={"archived": True}, headers=H)
    client.post("/api/v1/tags/manage", json={"action": "create", "name": "unused"}, headers=H)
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
    client.patch(f"/api/v1/items/{a}", json={"pinned": True}, headers=H)
    client.post(
        "/api/v1/dependencies/manage",
        json={"action": "add", "blocker_id": a, "blocked_id": b},
        headers=H,
    )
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


def test_the_export_streams_every_section_as_valid_json(client: TestClient) -> None:  # noqa: F811
    from notesmcp.services import export as export_service

    first = client.post("/api/v1/items", json={"title": "First", "is_task": True}, headers=H).json()
    second = client.post("/api/v1/items", json={"title": "Second"}, headers=H).json()
    client.post(
        "/api/v1/links/manage",
        json={"action": "add", "from_item_id": first["id"], "to_item_id": second["id"]},
        headers=H,
    )
    client.patch(f"/api/v1/items/{first['id']}", json={"assignee": "Sam"}, headers=H)
    pid = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "P"}, headers=H
    ).json()["id"]
    client.post(f"/api/v1/projects/{pid}/updates", json={"body": "On track"}, headers=H)
    client.post("/api/v1/saved-views", json={"name": "Mine", "state": {"tab": "all"}}, headers=H)
    body = json.loads(client.get("/api/v1/export", headers=H).body)
    assert list(body) == ["exported_at", "export_version", *export_service.SECTIONS]
    assert body["assignees"] == [{"item_id": first["id"], "assignee": "Sam"}]
    assert all("local_assignee" not in row for row in body["items"])
    assert [u["body"] for u in body["project_updates"]] == ["On track"]
    assert [v["name"] for v in body["saved_views"]] == ["Mine"]
    assert [(x["from_item_id"], x["to_item_id"]) for x in body["links"]] == [
        (first["id"], second["id"])
    ]


def test_items_are_read_a_page_at_a_time(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.services import export as export_service

    monkeypatch.setattr(export_service, "EXPORT_PAGE", 2)
    for i in range(5):
        client.post("/api/v1/items", json={"title": f"n{i}"}, headers=H)
    items = json.loads(client.get("/api/v1/export", headers=H).body)["items"]
    assert sorted(i["title"] for i in items) == [f"n{i}" for i in range(5)]


def test_an_empty_workspace_exports_valid_json(client: TestClient) -> None:  # noqa: F811
    body = json.loads(client.get("/api/v1/export", headers=H).body)
    assert body["items"] == [] and body["saved_views"] == []


def test_settings_says_exactly_what_the_export_holds() -> None:
    from pathlib import Path

    from notesmcp.services import export as export_service

    js = (
        Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "settings.js"
    ).read_text(encoding="utf-8")
    assert "Everything in one JSON file" not in js and "notesmcp --backup FILE" in js
    words = {
        "pinned": "pins",
        "attachments": "attachment details",
        "record_type_versions": "version history",
        "record_item_links": "links to items",
    }
    for section in export_service.SECTIONS:
        assert words.get(section, section.replace("_", " ")) in js, section


def test_a_failure_before_the_first_piece_is_an_error_not_a_truncated_download(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def busy(*args: object, **kwargs: object) -> list[object]:
        raise RuntimeError("database is busy")

    client.post("/api/v1/items", json={"title": "kept"})
    monkeypatch.setattr(client.app.state.service.cache, "list_saved_views", busy)
    response = client.get("/api/v1/export")
    assert response.status_code == 500
    assert "attachment" not in response.headers.get("content-disposition", "")


def test_the_export_is_complete_json_across_several_pages(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.services import export as service

    monkeypatch.setattr(service, "EXPORT_PAGE", 2)
    for i in range(5):
        client.post("/api/v1/items", json={"title": f"item {i}"})
    document = json.loads(client.get("/api/v1/export").body)
    assert sorted(i["title"] for i in document["items"]) == [f"item {i}" for i in range(5)]


def test_an_empty_workspace_still_exports_valid_json(client: TestClient) -> None:  # noqa: F811
    document = json.loads(client.get("/api/v1/export").body)
    assert document["items"] == [] and "saved_views" in document


async def _seed_local_only_data(cache: UnifiedCache, item: str, project: str) -> dict[str, str]:
    await cache.set_plan(item, "2026-12-07", evening=True)
    await cache.set_recurrence(item, "weeks:2")
    await cache.set_project_target(project, datetime(2027, 1, 31, tzinfo=UTC))
    await cache.add_attachment(
        id="att1",
        item_id=item,
        file_name="scan.pdf",
        mime_type="application/pdf",
        size_bytes=1234,
        stored_name="att1.pdf",
        added_by="me",
        created_at="2026-12-05T10:00:00+00:00",
    )
    await cache.set_agent_rule("delete_items", False)
    kind = await cache.create_record_type(
        project_id=project,
        name="Vendor",
        purpose="who we buy from",
        schema_json=json.dumps({"type": "object", "properties": {"name": {"type": "string"}}}),
        summary_fields=["name"],
        key_fields=["name"],
        mode="enforce",
        author="me",
    )
    archived = await cache.insert_record(
        type_id=kind["id"],
        project_id=project,
        data_json=json.dumps({"name": "Old Co"}),
        key_norm="old co",
        author="me",
        validated_version=1,
    )
    await cache.set_record_archived(archived["id"], True)
    record = await cache.insert_record(
        type_id=kind["id"],
        project_id=project,
        data_json=json.dumps({"name": "Acme"}),
        key_norm="acme",
        author="me",
        validated_version=1,
    )
    await cache.link_record_item(record["id"], item, "about")
    return {"type": kind["id"], "record": record["id"], "archived": archived["id"]}


def test_local_only_features_are_in_the_export(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "Call Acme", is_task=True)
    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Buying"}, headers=H
    ).json()["id"]
    cache = client.app.state.service.cache
    ids = asyncio.run(_seed_local_only_data(cache, item, project))
    body = json.loads(client.get("/api/v1/export", headers=H).body)
    assert body["export_version"] == 2
    assert body["plans"] == [{"item_id": item, "day": "2026-12-07", "evening": True}]
    assert body["repeat_rules"] == [{"item_id": item, "rule": "weeks:2"}]
    assert [t["project_id"] for t in body["project_targets"]] == [project]
    assert body["project_targets"][0]["target_at"].startswith("2027-01-31")
    [attachment] = body["attachments"]
    assert attachment["item_id"] == item and attachment["file_name"] == "scan.pdf"
    assert attachment["stored_name"] == "att1.pdf" and attachment["size_bytes"] == 1234
    assert body["agent_rules"] == {"delete_items": False}
    [kind] = body["record_types"]
    assert kind["id"] == ids["type"] and kind["schema"]["type"] == "object"
    assert [(v["type_id"], v["version"]) for v in body["record_type_versions"]] == [
        (ids["type"], 1)
    ]
    assert "schema" in body["record_type_versions"][0]
    by_id = {r["id"]: r for r in body["records"]}
    assert set(by_id) == {ids["record"], ids["archived"]}
    assert by_id[ids["record"]]["data"] == {"name": "Acme"}
    assert by_id[ids["archived"]]["archived"] is True
    assert [(x["record_id"], x["item_id"], x["link_type"]) for x in body["record_item_links"]] == [
        (ids["record"], item, "about")
    ]


def test_records_are_read_a_page_at_a_time(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.services import export as export_service

    monkeypatch.setattr(export_service, "EXPORT_PAGE", 2)
    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Many"}, headers=H
    ).json()["id"]
    cache = client.app.state.service.cache

    async def seed() -> None:
        kind = await cache.create_record_type(
            project_id=project,
            name="Row",
            purpose="",
            schema_json=json.dumps({"type": "object"}),
            summary_fields=[],
            key_fields=[],
            mode="report",
            author="me",
        )
        for n in range(5):
            await cache.insert_record(
                type_id=kind["id"],
                project_id=project,
                data_json=json.dumps({"n": n}),
                key_norm=None,
                author="me",
                validated_version=1,
            )

    asyncio.run(seed())
    records = json.loads(client.get("/api/v1/export", headers=H).body)["records"]
    assert sorted(r["data"]["n"] for r in records) == list(range(5))
