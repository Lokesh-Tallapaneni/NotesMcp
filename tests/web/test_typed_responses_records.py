"""The record routes publish named envelopes; only the user's own record fields are free-form."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.core.paths import UI_PREFIX
from notesmcp.web.app import create_app
from tests.records_shapes import job_types
from tests.web._openapi import fields, list_item, response_schema
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    c = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    project = c.post(f"{API}/projects", json={"name": "J"}, headers=H)
    c.project = project.json()["id"]  # type: ignore[attr-defined]
    c.post(
        f"{API}/record-types",
        json={
            "project_id": c.project,  # type: ignore[attr-defined]
            "definition": job_types("enforce")["Company"].to_json(),
        },
        headers=H,
    )
    yield c


@pytest.fixture(scope="module")
def spec(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = client.get("/openapi.json").json()
    return out


def names(spec: dict[str, Any], path: str, method: str = "get", prefix: str = API) -> set[str]:
    return set(fields(spec, response_schema(spec, f"{prefix}{path}", method)))


def test_record_reads_name_their_envelopes(spec: dict[str, Any]) -> None:
    assert names(spec, "/record-types/overview", prefix=UI_PREFIX) == {"projects"}
    assert names(spec, "/record-search", prefix=UI_PREFIX) == {
        "items",
        "next_cursor",
        "limit",
        "total",
    }
    assert names(spec, "/records/find", "post") == {
        "items",
        "next_cursor",
        "limit",
        "total",
        "violations",
    }
    assert names(spec, "/records/{record_id}") == {
        "id",
        "project",
        "type",
        "title",
        "record",
        "references",
        "referenced_by",
        "links",
        "violations",
    }
    assert names(spec, "/records", "post") == {"record", "created", "violations"}
    hit = fields(
        spec,
        list_item(
            spec, fields(spec, response_schema(spec, f"{UI_PREFIX}/record-search", "get"))["items"]
        ),
    )
    assert set(hit) == {"id", "title", "type", "project"}


def test_record_types_publish_their_list_and_one_type(spec: dict[str, Any]) -> None:
    assert set(fields(spec, response_schema(spec, f"{API}/record-types", "get"))) == {
        "items",
        "next_cursor",
        "limit",
        "total",
    }
    one = response_schema(spec, f"{API}/projects/{{project_id}}/record-types/{{type_name}}", "get")
    assert {
        "id",
        "name",
        "purpose",
        "version",
        "mode",
        "key_fields",
        "summary_fields",
        "fields",
        "records",
        "violations",
    } <= set(fields(spec, one))
    for method, path in (
        ("post", "/record-types"),
        ("put", "/record-types/{type_id}"),
        ("patch", "/record-types/{type_id}"),
        ("post", "/record-types/{type_id}/archive"),
    ):
        written = set(fields(spec, response_schema(spec, f"{API}{path}", method)))
        assert {"id", "project_id", "name", "version"} <= written, (method, path)


def test_record_history_names_its_fields(spec: dict[str, Any]) -> None:
    for path in ("versions", "violations", "failures"):
        assert names(spec, f"/record-history/{path}") == {"items", "next_cursor", "limit", "total"}
    assert names(spec, "/record-history/failures/{failure_id}", "delete") == set()
    assert {"id", "archived"} <= names(spec, "/records/{record_id}/archive", "post")
    assert {"id", "archived"} <= names(spec, "/records/{record_id}/restore", "post")
    assert names(spec, "/records/{record_id}", "delete") == set()
    link = names(spec, "/links", "post")
    assert link == {"from_item_id", "from_record_id", "to_item_id", "link_type"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    project = client.project  # type: ignore[attr-defined]
    made = client.post(
        f"{API}/records",
        json={"project_id": project, "type_name": "Company", "values": {"name": "Google"}},
        headers=H,
    ).json()
    assert set(made) == {"record", "created", "violations"}
    rid = made["record"]["id"]
    page = client.get(f"{API}/records/{rid}", headers=H).json()
    assert page["title"] and page["project"]["name"] == "J"
    found = client.post(
        f"{API}/records/find", json={"project_id": project, "type_name": "Company"}, headers=H
    ).json()
    assert found["total"] == 1 and found["items"][0]["name"] == "Google"
    hits = client.get(f"{UI_PREFIX}/record-search?q=Goo", headers=H).json()
    assert hits["items"][0]["type"] == "Company"
    types = client.get(f"{API}/record-types?project_id={project}", headers=H).json()
    assert types["items"][0]["name"] == "Company"
    detail = client.get(f"{API}/projects/{project}/record-types/Company", headers=H).json()
    assert detail["name"] == "Company" and detail["fields"]
    overview = client.get(f"{UI_PREFIX}/record-types/overview", headers=H).json()
    assert overview["projects"][0]["types"][0]["mode"]
    assert (
        client.get(f"{API}/record-history/failures?project_id={project}", headers=H).json()["items"]
        == []
    )
    archived = client.post(f"{API}/records/{rid}/archive", headers=H).json()
    assert archived["id"] == rid and archived["archived"] is True
