"""The record routes publish named envelopes; only the user's own record fields are free-form."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.records_shapes import job_types
from tests.web._openapi import fields, list_item, resolve, response_schema
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    c = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    project = c.post(f"{API}/projects/manage", json={"action": "create", "name": "J"}, headers=H)
    c.project = project.json()["id"]  # type: ignore[attr-defined]
    c.post(
        f"{API}/record-types/manage",
        json={
            "action": "define",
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


def names(spec: dict[str, Any], path: str, method: str = "get") -> set[str]:
    return set(fields(spec, response_schema(spec, f"{API}{path}", method)))


def test_record_reads_name_their_envelopes(spec: dict[str, Any]) -> None:
    assert names(spec, "/record-types/overview") == {"projects"}
    assert names(spec, "/record-search") == {"total", "truncated", "rows"}
    assert names(spec, "/records/find", "post") == {
        "total",
        "truncated",
        "next_cursor",
        "rows",
        "error",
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
        list_item(spec, fields(spec, response_schema(spec, f"{API}/record-search", "get"))["rows"]),
    )
    assert set(hit) == {"id", "title", "type", "project"}


def test_record_types_publish_their_two_shapes(spec: dict[str, Any]) -> None:
    schema = spec["paths"][f"{API}/record-types"]["get"]["responses"]["200"]["content"]
    shapes = [
        set(fields(spec, resolve(spec, s))) for s in schema["application/json"]["schema"]["oneOf"]
    ]
    assert {"types"} in shapes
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
    } in shapes
    manage = spec["paths"][f"{API}/record-types/manage"]["post"]["responses"]["200"]["content"]
    both = [
        set(fields(spec, resolve(spec, s))) for s in manage["application/json"]["schema"]["oneOf"]
    ]
    assert {"ok"} in both
    assert any({"id", "project_id", "name", "version"} <= s for s in both)


def test_record_history_names_its_fields(spec: dict[str, Any]) -> None:
    assert names(spec, "/record-history/versions") == {"versions"}
    assert names(spec, "/record-history/violations") == {
        "total",
        "truncated",
        "next_offset",
        "rows",
    }
    assert names(spec, "/record-history/failures") == {
        "total",
        "truncated",
        "next_offset",
        "entries",
    }
    assert names(spec, "/record-history/failures/{failure_id}", "delete") == {"ok"}
    assert names(spec, "/records/manage", "post") == {"ok"}
    assert names(spec, "/records/{record_id}/links", "post") == {"ok"}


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
    assert found["total"] == 1 and found["rows"][0]["name"] == "Google"
    hits = client.get(f"{API}/record-search?q=Goo", headers=H).json()
    assert hits["rows"][0]["type"] == "Company"
    types = client.get(f"{API}/record-types?project_id={project}", headers=H).json()
    assert types["types"][0]["name"] == "Company"
    detail = client.get(
        f"{API}/record-types?project_id={project}&type_name=Company", headers=H
    ).json()
    assert detail["name"] == "Company" and detail["fields"]
    overview = client.get(f"{API}/record-types/overview", headers=H).json()
    assert overview["projects"][0]["types"][0]["mode"]
    assert (
        client.get(f"{API}/record-history/failures?project_id={project}", headers=H).json()[
            "entries"
        ]
        == []
    )
    assert client.post(
        f"{API}/records/manage", json={"action": "archive", "record_id": rid}, headers=H
    ).json() == {"ok": True}
