"""The item view, authors and attachment routes publish named fields (docs/api-schema-gaps.md)."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web._openapi import fields, list_item, map_value, response_schema
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}

VIEW = {
    "item",
    "project_name",
    "tag_names",
    "external_url",
    "external_id",
    "source",
    "meta",
    "last_changed",
    "links",
    "relationships",
    "days_overdue",
    "placeholder",
    "remote_attachments",
    "priority",
    "repeat",
    "plan",
    "mentioned_in",
    "created_by",
    "rendered_body",
    "item_refs",
    "status",
    "can",
}
ATTACHMENT = {
    "id",
    "item_id",
    "file_name",
    "mime_type",
    "size_bytes",
    "source",
    "upstream_url",
    "added_by",
    "created_at",
    "inline",
    "url",
}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.fixture(scope="module")
def spec(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = client.get("/openapi.json").json()
    return out


def test_item_view_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/ui/items/{item_id}/view", "get")
    assert set(fields(spec, schema)) == VIEW
    links = fields(spec, fields(spec, schema)["links"])
    assert set(links) == {"outgoing", "incoming"}
    link = fields(spec, list_item(spec, links["outgoing"]))
    assert set(link) == {
        "item_id",
        "link_type",
        "created_at",
        "item_title",
        "item_source",
        "item_is_task",
        "item_done",
    }


def test_authors_is_a_map_of_named_entries(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/v1/items/authors", "post")
    assert set(fields(spec, schema)) == {"authors"}
    entry = map_value(spec, fields(spec, schema)["authors"])
    assert set(fields(spec, entry)) == {"actor", "is_agent"}


def test_attachment_routes_name_their_fields(spec: dict[str, Any]) -> None:
    listed = response_schema(spec, "/api/v1/items/{item_id}/attachments", "get")
    assert set(fields(spec, listed)) == {"items", "next_cursor", "limit", "total"}
    one = fields(spec, list_item(spec, fields(spec, listed)["items"]))
    assert set(one) == ATTACHMENT
    uploaded = response_schema(spec, "/api/v1/items/{item_id}/attachments", "post")
    assert set(fields(spec, uploaded)) == ATTACHMENT
    deleted = response_schema(spec, "/api/v1/attachments/{attachment_id}", "delete")
    assert set(fields(spec, deleted)) == set()


def test_the_answers_are_unchanged(client: TestClient) -> None:
    made = client.post(
        "/api/v1/items", json={"title": "Viewed", "is_task": True, "tags": ["x"]}, headers=H
    ).json()["id"]
    view = client.get(f"/api/ui/items/{made}/view", headers=H).json()
    assert set(view) == VIEW and view["item"]["title"] == "Viewed"
    assert view["relationships"]["item_id"] == made and view["links"] == {
        "outgoing": [],
        "incoming": [],
    }
    authors = client.post("/api/v1/items/authors", json={"ids": [made]}, headers=H).json()
    assert set(authors) == {"authors"}
    body = {"file_name": "a.txt", "content_base64": base64.b64encode(b"hello").decode()}
    up = client.post(f"/api/v1/items/{made}/attachments", json=body, headers=H).json()
    assert set(up) == ATTACHMENT
    listed = client.get(f"/api/v1/items/{made}/attachments", headers=H).json()
    assert [a["id"] for a in listed["items"]] == [up["id"]]
    assert client.delete(f"/api/v1/attachments/{up['id']}", headers=H).status_code == 204
