"""Searching every project's records by the words in their text fields."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import pytest
from veloce import TestClient

from tests.records_shapes import book_types, job_types
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _project(client: TestClient, name: str) -> str:  # noqa: F811
    return str(client.post("/api/v1/projects", json={"name": name}, headers=H).json()["id"])


def _define(client: TestClient, project: str, types: dict[str, Any], *names: str) -> None:  # noqa: F811
    for name in names:
        body = {"project_id": project, "definition": types[name].to_json()}
        assert client.post("/api/v1/record-types", json={**body}, headers=H).status_code == 201


def _write(client: TestClient, project: str, type_name: str, values: dict) -> str:  # noqa: F811
    body = {"project_id": project, "type_name": type_name, "values": values}
    return str(client.post("/api/v1/records", json=body, headers=H).json()["record"]["id"])


def _world(client: TestClient) -> dict[str, str]:  # noqa: F811
    jobs, books = _project(client, "Jobs"), _project(client, "Books")
    _define(client, jobs, job_types("enforce"), "Company", "Contact", "Job")
    _define(client, books, book_types("enforce"), "Author", "Tag", "Book")
    google = _write(
        client, jobs, "Company", {"name": "Google", "notes": "Interviewed in Mountain View"}
    )
    _write(client, jobs, "Company", {"name": "Stripe"})
    _write(client, jobs, "Job", {"title": "Backend Engineer", "company": google})
    dune = _write(client, books, "Book", {"title": "Dune"})
    return {"jobs": jobs, "books": books, "google": google, "dune": dune}


def _search(client: TestClient, q: str, **extra: Any) -> dict[str, Any]:  # noqa: F811
    query = "&".join([f"q={q}", *(f"{k}={v}" for k, v in extra.items())])
    return dict(client.get(f"/api/ui/record-search?{query}", headers=H).json())


def test_a_search_finds_records_in_any_project_by_their_text(client: TestClient) -> None:  # noqa: F811
    world = _world(client)
    found = _search(client, "GOOGLE")
    assert found["total"] == 1
    row = found["items"][0]
    assert row == {
        "id": world["google"],
        "title": "Google",
        "type": "Company",
        "project": {"id": world["jobs"], "name": "Jobs"},
    }
    assert _search(client, "dune")["items"][0]["project"]["name"] == "Books"
    assert _search(client, "mountain")["items"][0]["title"] == "Google"


def test_a_search_is_limited_and_says_how_many_matched(client: TestClient) -> None:  # noqa: F811
    _world(client)
    found = _search(client, "e", limit=2)
    assert len(found["items"]) == 2 and found["total"] > 2 and found["next_cursor"] is not None


def test_a_blank_or_unmatched_search_returns_nothing(client: TestClient) -> None:  # noqa: F811
    _world(client)
    assert _search(client, "zebra") == {"total": 0, "limit": 10, "next_cursor": None, "items": []}
    assert _search(client, "%20%20")["items"] == []


def test_an_archived_record_does_not_turn_up(client: TestClient) -> None:  # noqa: F811
    world = _world(client)
    archive = {"project_id": world["books"], "type_name": "Book", "record_id": world["dune"]}
    client.post("/api/v1/records", json={**archive, "archived": True}, headers=H)
    assert _search(client, "dune")["items"] == []


def test_a_record_in_a_type_with_no_text_fields_is_never_a_result(client: TestClient) -> None:  # noqa: F811
    project = _project(client, "Numbers")
    definition = {"name": "Count", "purpose": "", "fields": [{"name": "n", "kind": "number"}]}
    client.post(
        "/api/v1/record-types",
        json={"project_id": project, "definition": definition},
        headers=H,
    )
    client.post(
        "/api/v1/records",
        json={"project_id": project, "type_name": "Count", "values": {"n": 5}},
        headers=H,
    )
    assert _search(client, "5")["items"] == []


def test_each_word_may_match_anywhere_in_the_record(client: TestClient) -> None:  # noqa: F811
    world = _world(client)
    # Words that are not next to each other, in either order, and split over two fields.
    for q in ("View%20Mountain", "google%20view", "Interviewed%20View", "view%20Google"):
        found = _search(client, q)
        assert [r["id"] for r in found["items"]] == [world["google"]], q
    assert _search(client, "google%20dune")["total"] == 0


def test_a_word_matches_whatever_its_case_in_any_script(client: TestClient) -> None:  # noqa: F811
    # SQLite's lower() folds ASCII only, so "zürich" missed "ZÜRICH"; item search folds all.
    world = _world(client)
    office = _write(client, world["jobs"], "Company", {"name": "ZÜRICH Ölwerke"})
    for q in ("zürich", "ölwerke", "Zürich ÖLWERKE"):
        assert [r["id"] for r in _search(client, quote(q))["items"]] == [office], q


NOPE = "01NOPROJECT0000000000000000"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get", f"/api/v1/record-history/versions?project_id={NOPE}&type_name=Job", None),
        ("get", f"/api/v1/record-history/violations?project_id={NOPE}&type_name=Job", None),
        ("get", f"/api/v1/record-history/failures?project_id={NOPE}", None),
        ("get", f"/api/v1/record-types?project_id={NOPE}", None),
        ("get", f"/api/v1/projects/{NOPE}/record-types/Job", None),
        ("post", "/api/v1/records/find", {"project_id": NOPE, "type_name": "Job"}),
        ("post", "/api/v1/records", {"project_id": NOPE, "type_name": "Job", "values": {}}),
        (
            "post",
            "/api/v1/record-types",
            {"project_id": NOPE, "definition": book_types("enforce")["Author"].to_json()},
        ),
    ],
)
def test_every_record_route_says_an_unknown_project_is_not_found(
    client: TestClient,  # noqa: F811
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    answer = client.request(method.upper(), path, json=body, headers=H)
    assert answer.status_code == 404, answer.text
    assert f"project not found: {NOPE}" in answer.text


def test_paging_a_search_reads_each_record_once_and_finds_every_match(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.cache.records import RecordStore

    _world(client)
    whole = [r["id"] for r in _search(client, "e", limit=50)["items"]]
    real = RecordStore.search_records_of_types
    asked: list[int] = []

    async def counting(self: RecordStore, *args: Any, **kwargs: Any) -> Any:
        asked.append(kwargs["limit"])
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(RecordStore, "search_records_of_types", counting)
    paged: list[str] = []
    cursor = None
    while True:
        found = _search(client, "e", limit=1, **({"cursor": quote(cursor)} if cursor else {}))
        paged += [r["id"] for r in found["items"]]
        cursor = found["next_cursor"]
        if cursor is None:
            break
    assert paged == whole and len(whole) > 2
    # A later page never re-reads the rows before it.
    assert max(asked) <= 1


def test_the_types_overview_lists_each_projects_types_once(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.cache.records import RecordStore

    _world(client)
    real = RecordStore.list_record_types_of
    calls: list[list[str]] = []

    async def counting(self: RecordStore, project_ids: Any) -> Any:
        calls.append(list(project_ids))
        return await real(self, project_ids)

    monkeypatch.setattr(RecordStore, "list_record_types_of", counting)
    found = client.get("/api/ui/record-types/overview", headers=H).json()
    assert sorted(p["name"] for p in found["projects"]) == ["Books", "Jobs"]
    assert all(t["mode"] == "enforce" for p in found["projects"] for t in p["types"])
    # Both projects' types in one read.
    assert len(calls) == 1 and len(calls[0]) == 2
