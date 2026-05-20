"""Tests for AzureDevOpsAdapter.sync() — area tree + work-item ingestion."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import Item, ItemQuery

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 20, 10, 0, tzinfo=UTC)


def _areas_body(children: list[dict]) -> dict:
    return {
        "id": 1,
        "name": "myproj",
        "path": "\\myproj\\Area",
        "children": children,
    }


def _wi(az_id: int, state: str = "To Do", **field_overrides: object) -> dict:
    fields: dict = {
        "System.Title": f"Item {az_id}",
        "System.Description": "",
        "System.State": state,
        "System.AreaPath": "myproj\\Backend",
        "System.CreatedDate": "2026-05-20T10:00:00Z",
        "System.ChangedDate": "2026-05-20T11:00:00Z",
    }
    fields.update(field_overrides)
    return {"id": az_id, "fields": fields}


def _register_sync_mocks(
    respx_mock: respx.MockRouter,
    *,
    areas: dict | None = None,
    wiql_ids: list[int] | None = None,
    work_items: list[dict] | None = None,
) -> None:
    if areas is None:
        areas = _areas_body([{"id": 2, "name": "Backend", "children": []}])
    if wiql_ids is None:
        wiql_ids = [101, 102]
    if work_items is None:
        work_items = [_wi(101), _wi(102)]
    respx_mock.get("/wit/classificationnodes/areas").mock(
        return_value=httpx.Response(200, json=areas)
    )
    respx_mock.post("/wit/wiql").mock(
        return_value=httpx.Response(
            200, json={"workItems": [{"id": i} for i in wiql_ids]}
        )
    )
    respx_mock.get("/wit/workitems").mock(
        return_value=httpx.Response(200, json={"value": work_items})
    )


async def test_first_sync_pulls_areas_and_workitems(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    _register_sync_mocks(respx_mock)
    await adapter.sync()
    projects = await adapter.list_projects()
    assert len(projects) == 1
    assert projects[0].name == "Backend"
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 2


async def test_sync_resolves_area_path_to_project(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    _register_sync_mocks(
        respx_mock,
        work_items=[_wi(101, **{"System.AreaPath": "myproj\\Backend"})],
        wiql_ids=[101],
    )
    await adapter.sync()
    projects = await adapter.list_projects()
    assert len(projects) == 1
    project = projects[0]
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 1
    assert items[0].project_id == project.id


async def test_second_sync_includes_changed_date_filter(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    captured_bodies: list[bytes] = []

    def _capture(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(request.content)
        return httpx.Response(200, json={"workItems": []})

    _register_sync_mocks(respx_mock, wiql_ids=[101], work_items=[_wi(101)])
    await adapter.sync()

    # Replace WIQL mock with a capturing side-effect for second sync.
    respx_mock.pop("post /wit/wiql", default=None)  # type: ignore[call-arg]
    respx_mock.post("/wit/wiql").mock(side_effect=_capture)
    await adapter.sync()

    assert len(captured_bodies) == 1
    body = json.loads(captured_bodies[0])
    assert "System.ChangedDate" in body["query"]


async def test_sync_preserves_local_only_fields(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    due = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    item = Item(
        id=new_item_id(),
        title="Local item",
        body="",
        is_task=True,
        done=False,
        done_at=None,
        due_at=due,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
    )
    respx_mock.post("/wit/workitems/$Task").mock(
        return_value=httpx.Response(200, json=_wi(201))
    )
    await adapter.create_item(item)

    _register_sync_mocks(
        respx_mock,
        wiql_ids=[201],
        work_items=[_wi(201)],
    )
    await adapter.sync()

    # The synced item should preserve due_at set locally.
    row = await adapter._cache.get_item_id_by_az_id(201)
    assert row is not None
    cached = await adapter._cache.get_item_row(row)
    assert cached is not None
    assert cached["due_at"] == due.isoformat()


async def test_sync_done_state(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    _register_sync_mocks(
        respx_mock,
        wiql_ids=[301],
        work_items=[_wi(301, state="Done")],
    )
    await adapter.sync()
    items = await adapter.find_items(ItemQuery(done=True))
    assert len(items) == 1
    assert items[0].done is True


async def test_sync_replaces_tags(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    _register_sync_mocks(
        respx_mock,
        wiql_ids=[401],
        work_items=[_wi(401, **{"System.Tags": "bug; urgent"})],
    )
    await adapter.sync()
    tags = await adapter.list_tags()
    tag_names = {t.name for t in tags}
    assert "bug" in tag_names
    assert "urgent" in tag_names
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 1
    assert len(items[0].tag_ids) == 2
