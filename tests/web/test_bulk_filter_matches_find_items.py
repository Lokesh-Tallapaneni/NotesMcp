"""bulk_apply takes exactly the list filters find_items takes, and reads them the same way."""

from __future__ import annotations

import inspect
from typing import Any

from veloce import TestClient

from notesmcp.services import item_queries
from notesmcp.web.api.queries import find_items
from notesmcp.web.schemas import ItemQueryRequest
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}

# find_items arguments that page or shape the answer rather than pick items.
_NOT_BULK_FILTERS = frozenset({"svc", "cursor", "with_total"}) | item_queries._NOT_LIST_FILTERS


def test_bulk_query_fields_are_the_find_items_list_filters() -> None:
    find_filters = set(inspect.signature(find_items).parameters) - _NOT_BULK_FILTERS
    assert set(ItemQueryRequest.model_fields) == find_filters


def test_the_shared_query_builder_takes_every_bulk_filter() -> None:
    builder = set(inspect.signature(item_queries.build_item_query).parameters) - {"day"}
    assert builder | {"tags", "source"} == set(ItemQueryRequest.model_fields)


def _make(client: TestClient, title: str, **fields: object) -> str:  # noqa: F811
    body = {"title": title, "is_task": True, **fields}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _archive(client: TestClient, query: dict[str, object]) -> dict[str, Any]:  # noqa: F811
    response = client.post(
        "/api/v1/items/bulk", json={"action": "archive", "query": query}, headers=H
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


def _applied(body: dict[str, Any]) -> list[str]:
    return [r["id"] for r in body["results"] if r["ok"]]


def test_bulk_apply_reads_no_project_like_find_items(client: TestClient) -> None:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "Work"}, headers=H).json()
    _make(client, "filed", project_id=project["id"])
    inbox = _make(client, "loose")
    listed = client.get(
        "/api/v1/queries/find-items", params={"no_project": "true"}, headers=H
    ).json()
    assert [i["id"] for i in listed["items"]] == [inbox]
    assert _applied(_archive(client, {"no_project": True})) == [inbox]


def test_bulk_apply_reads_tag_names_like_find_items(client: TestClient) -> None:  # noqa: F811
    tagged = _make(client, "tagged", tags=["errand"])
    _make(client, "plain")
    assert _applied(_archive(client, {"tags": ["errand"]})) == [tagged]


def test_bulk_apply_refuses_an_unknown_tag_name(client: TestClient) -> None:  # noqa: F811
    _make(client, "plain")
    response = client.post(
        "/api/v1/items/bulk",
        json={"action": "archive", "query": {"tags": ["nope"]}},
        headers=H,
    )
    assert response.status_code == 404
