"""Tests for AzureDevOpsAdapter project write methods and get_or_create_tag."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter
from notesmcp.core.errors import ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import ProjectId, new_project_id
from notesmcp.core.models import Project

pytestmark = pytest.mark.asyncio

_NOW = datetime(2026, 5, 20, 10, 0, tzinfo=UTC)


def _project(**overrides: object) -> Project:
    base: dict = dict(
        id=new_project_id(),
        name="Backend",
        parent_id=None,
        archived=False,
        created_at=_NOW,
        updated_at=_NOW,
    )
    base.update(overrides)
    return Project(**base)


def _area_resp(az_id: int, name: str, path: str) -> httpx.Response:
    return httpx.Response(200, json={"id": az_id, "name": name, "path": path})


async def test_create_project_posts_area_node(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/wit/classificationnodes/areas", name="create_area").mock(
        return_value=_area_resp(50, "Backend", "myproj\\Backend")
    )
    project = _project(name="Backend")
    await adapter.create_project(project)

    az_node_id = await adapter._cache.get_project_az_node_id(project.id)
    az_path = await adapter._cache.get_project_az_path(project.id)
    assert az_node_id == 50
    assert az_path == "myproj\\Backend"


async def test_create_project_with_parent(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/wit/classificationnodes/areas", name="create_parent").mock(
        return_value=_area_resp(10, "Backend", "myproj\\Backend")
    )
    parent = _project(name="Backend")
    await adapter.create_project(parent)

    respx_mock.post(
        "/wit/classificationnodes/areas/Backend", name="create_child"
    ).mock(return_value=_area_resp(11, "Sub", "myproj\\Backend\\Sub"))
    child = _project(name="Sub", parent_id=parent.id)
    await adapter.create_project(child)

    az_path = await adapter._cache.get_project_az_path(child.id)
    assert az_path == "myproj\\Backend\\Sub"


async def test_create_project_unknown_parent_raises(
    adapter: AzureDevOpsAdapter,
) -> None:
    project = _project(name="Orphan", parent_id=ProjectId(new_project_id()))
    with pytest.raises(NotFoundError):
        await adapter.create_project(project)


async def test_create_project_duplicate_raises_conflict(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/wit/classificationnodes/areas", name="create_area").mock(
        return_value=_area_resp(50, "Backend", "myproj\\Backend")
    )
    project = _project(name="Backend")
    await adapter.create_project(project)
    with pytest.raises(ConflictError):
        await adapter.create_project(project)


async def test_update_project_patches_node(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/wit/classificationnodes/areas", name="create_area").mock(
        return_value=_area_resp(50, "Backend", "myproj\\Backend")
    )
    project = _project(name="Backend")
    await adapter.create_project(project)

    respx_mock.patch(
        "/wit/classificationnodes/areas/Backend", name="update_area"
    ).mock(return_value=httpx.Response(200, json={"id": 50, "name": "Frontend"}))
    updated = replace(project, name="Frontend")
    await adapter.update_project(updated)

    rows = await adapter._cache.list_project_rows(include_archived=True)
    row = next(r for r in rows if r["id"] == project.id)
    assert row["name"] == "Frontend"
    assert row["az_path"] == "myproj\\Frontend"


async def test_update_project_missing_raises(
    adapter: AzureDevOpsAdapter,
) -> None:
    project = _project(name="Ghost")
    with pytest.raises(NotFoundError):
        await adapter.update_project(project)


async def test_update_project_cycle_raises(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    counter = {"n": 0}

    def _area_handler(request: httpx.Request) -> httpx.Response:
        counter["n"] += 1
        return _area_resp(counter["n"], f"p{counter['n']}", f"myproj\\p{counter['n']}")

    # Use url__regex to catch all classificationnodes POST calls regardless of sub-path.
    respx_mock.post(url__regex=r"classificationnodes/areas", name="create_areas").mock(
        side_effect=_area_handler
    )

    p1 = _project(name="p1")
    await adapter.create_project(p1)
    p2 = _project(name="p2", parent_id=p1.id)
    await adapter.create_project(p2)
    p3 = _project(name="p3", parent_id=p2.id)
    await adapter.create_project(p3)

    p1_cycled = replace(p1, parent_id=p3.id)
    with pytest.raises(CycleError):
        await adapter.update_project(p1_cycled)


async def test_archive_project_marks_archived(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/wit/classificationnodes/areas", name="create_area").mock(
        return_value=_area_resp(50, "Backend", "myproj\\Backend")
    )
    project = _project(name="Backend")
    await adapter.create_project(project)
    await adapter.archive_project(project.id)

    rows = await adapter._cache.list_project_rows(include_archived=True)
    row = next(r for r in rows if r["id"] == project.id)
    assert row["archived"] == 1


async def test_archive_project_missing_raises(
    adapter: AzureDevOpsAdapter,
) -> None:
    with pytest.raises(NotFoundError):
        await adapter.archive_project(ProjectId(new_project_id()))


async def test_get_or_create_tag_creates_and_is_idempotent(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    tag1 = await adapter.get_or_create_tag("bug")
    assert tag1.id == "az-tag-bug"
    assert tag1.name == "bug"

    tag2 = await adapter.get_or_create_tag("bug")
    assert tag2.id == tag1.id
    assert tag2.name == "bug"
