"""GET/POST/DELETE /projects/{id}/people, and the old suggestions route is gone."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache._project_people import StoredPerson
from tests.web.conftest import aggregator_app

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"


@pytest.fixture
def app() -> Iterator[tuple[AggregatorService, TestClient]]:
    svc, client = aggregator_app()
    yield svc, client
    asyncio.run(svc.cache.close())


def _local_project(client: TestClient, name: str = "Home") -> str:
    r = client.post(f"{API}/projects", json={"name": name}, headers=H)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _sam(pid: str, email: str) -> StoredPerson:
    return StoredPerson(
        person_id=pid, display_name="Sam", detail=email, native_id=None, origin="source"
    )


def test_people_route_lists_source_people_with_detail(
    app: tuple[AggregatorService, TestClient],
) -> None:
    svc, client = app
    asyncio.run(svc.cache.upsert_project(id="pg", source="github", external_id="o/r", name="o/r"))
    asyncio.run(
        svc.cache.replace_source_people(
            "pg", [_sam("s1", "s1@example.com"), _sam("s2", "s2@example.com")]
        )
    )
    body = client.get(f"{API}/projects/pg/people", headers=H).json()
    assert body["items"] == [
        {"id": "s1", "name": "Sam", "detail": "s1@example.com"},
        {"id": "s2", "name": "Sam", "detail": "s2@example.com"},
    ]
    assert body["source"] == "github"
    assert (body["can_add"], body["next_cursor"], body["total"]) == (False, None, 2)


def test_add_local_person_201_then_duplicate_409(
    app: tuple[AggregatorService, TestClient],
) -> None:
    _svc, client = app
    project = _local_project(client)
    r = client.post(f"{API}/projects/{project}/people", json={"name": " Mira "}, headers=H)
    assert r.status_code == 201, r.text
    assert r.json() == {"id": "Mira", "name": "Mira", "detail": None}
    again = client.post(f"{API}/projects/{project}/people", json={"name": "mira"}, headers=H)
    assert again.status_code == 409
    listed = client.get(f"{API}/projects/{project}/people", headers=H).json()
    assert listed["items"] == [{"id": "Mira", "name": "Mira", "detail": None}]
    assert listed["can_assign"] is True
    assert listed["can_add"] is True


def test_add_person_to_synced_project_is_4xx(app: tuple[AggregatorService, TestClient]) -> None:
    svc, client = app
    asyncio.run(svc.cache.upsert_project(id="pg", source="github", external_id="o/r", name="o/r"))
    r = client.post(f"{API}/projects/pg/people", json={"name": "Mira"}, headers=H)
    assert r.status_code == 422
    assert r.json()["details"]["field"] == "project_id"


@pytest.mark.parametrize("name", ["Mira (PM)", "a]b"])
def test_add_person_refuses_names_a_mention_cannot_hold(
    app: tuple[AggregatorService, TestClient], name: str
) -> None:
    _svc, client = app
    project = _local_project(client)
    r = client.post(f"{API}/projects/{project}/people", json={"name": name}, headers=H)
    assert r.status_code == 422


def test_delete_local_person_204_then_404(app: tuple[AggregatorService, TestClient]) -> None:
    _svc, client = app
    project = _local_project(client)
    client.post(f"{API}/projects/{project}/people", json={"name": "Mira"}, headers=H)
    assert client.delete(f"{API}/projects/{project}/people/Mira", headers=H).status_code == 204
    assert client.delete(f"{API}/projects/{project}/people/Mira", headers=H).status_code == 404


def test_people_of_unknown_project_is_404(app: tuple[AggregatorService, TestClient]) -> None:
    _svc, client = app
    assert client.get(f"{API}/projects/nope/people", headers=H).status_code == 404


def test_queries_assignees_route_is_gone(app: tuple[AggregatorService, TestClient]) -> None:
    _svc, client = app
    assert client.get(f"{API}/queries/assignees", headers=H).status_code == 404
