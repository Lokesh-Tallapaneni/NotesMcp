"""Records reads (the search's Records group, the Records page) cost the same however many
projects and types there are."""

from __future__ import annotations

from typing import Any

from veloce import TestClient

from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _kind(name: str) -> RecordTypeDef:
    return RecordTypeDef(
        name=name,
        purpose="A thing to track",
        fields=(FieldDef("title", FieldKind.TEXT, required=True),),
        summary_fields=("title",),
        key_fields=("title",),
        mode="enforce",
    )


def _post(c: TestClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    r = c.post(path, json=body, headers=H)
    assert r.status_code in (200, 201), (path, r.text)
    return dict(r.json())


def _types_with_a_record(c: TestClient, project: str, names: list[str]) -> None:
    for name in names:
        _post(
            c, "/api/v1/record-types", {"project_id": project, "definition": _kind(name).to_json()}
        )
        _post(
            c,
            "/api/v1/records",
            {"project_id": project, "type_name": name, "values": {"title": f"Acme {name}"}},
        )


def _queries(c: TestClient, path: str) -> tuple[int, dict[str, Any]]:
    db = c.app.state.service.cache._db
    real, count = db.query, 0

    def query(sql: str, params: Any = ()) -> Any:
        nonlocal count
        count += 1
        return real(sql, params)

    db.query = query
    try:
        r = c.get(path, headers=H)
    finally:
        db.query = real
    assert r.status_code == 200, r.text
    return count, r.json()


def test_the_search_reads_as_often_for_many_types_as_for_one(client: TestClient) -> None:  # noqa: F811
    first = _post(client, "/api/v1/projects", {"name": "Sales"})["id"]
    _types_with_a_record(client, first, ["Company"])
    few, one = _queries(client, "/api/ui/record-search?q=acme")
    assert one["total"] == 1
    second = _post(client, "/api/v1/projects", {"name": "Ops"})["id"]
    _types_with_a_record(client, first, ["Vendor", "Partner"])
    _types_with_a_record(client, second, ["Supplier", "Carrier"])
    many, five = _queries(client, "/api/ui/record-search?q=acme")
    assert five["total"] == 5
    assert many == few


def test_the_rows_come_type_by_type_and_page_across_types(client: TestClient) -> None:  # noqa: F811
    sales = _post(client, "/api/v1/projects", {"name": "Sales"})["id"]
    _types_with_a_record(client, sales, ["Company", "Vendor", "Partner"])
    first = client.get("/api/ui/record-search?q=acme&limit=2", headers=H).json()
    assert [r["type"] for r in first["items"]] == ["Company", "Vendor"]
    rest = client.get(
        f"/api/ui/record-search?q=acme&limit=2&cursor={first['next_cursor']}", headers=H
    ).json()
    assert [r["type"] for r in rest["items"]] == ["Partner"] and rest["next_cursor"] is None
    assert {r["project"]["name"] for r in first["items"]} == {"Sales"}


def test_the_types_overview_reads_as_often_for_many_projects_as_for_one(
    client: TestClient,  # noqa: F811
) -> None:
    first = _post(client, "/api/v1/projects", {"name": "Sales"})["id"]
    _types_with_a_record(client, first, ["Company"])
    few, one = _queries(client, "/api/ui/record-types/overview")
    assert [p["name"] for p in one["projects"]] == ["Sales"]
    for name in ("Ops", "Hiring", "Legal"):
        project = _post(client, "/api/v1/projects", {"name": name})["id"]
        _types_with_a_record(client, project, [f"{name}Kind", f"{name}Other"])
    many, four = _queries(client, "/api/ui/record-types/overview")
    assert [p["name"] for p in four["projects"]] == ["Hiring", "Legal", "Ops", "Sales"]
    assert [t["records"] for t in four["projects"][0]["types"]] == [1, 1]
    assert many == few
