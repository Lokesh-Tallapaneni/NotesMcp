"""Tests for AzureDevOpsAdapter item write methods."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter
from notesmcp.core.errors import AdapterError, ConflictError, NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, ProjectId, new_item_id
from notesmcp.core.models import Item

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 20, 10, 0, tzinfo=UTC)


def _item(**overrides: object) -> Item:
    base: dict = dict(
        id=new_item_id(),
        title="t",
        body="",
        is_task=True,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
    )
    base.update(overrides)
    return Item(**base)


def _wi(az_id: int, state: str = "To Do", **field_overrides: object) -> dict:
    fields: dict = {
        "System.Title": "t",
        "System.Description": "",
        "System.State": state,
        "System.CreatedDate": "2026-05-20T10:00:00Z",
        "System.ChangedDate": "2026-05-20T10:00:00Z",
    }
    fields.update(field_overrides)
    return {"id": az_id, "fields": fields}


async def test_create_item_posts_patch_and_caches(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(200, json=_wi(101))
    )
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["id"] == item.id
    assert row["az_id"] == 101
    assert row["done"] == 0


async def test_create_item_overlays_local_fields(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    due = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    item = _item(due_at=due)
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(200, json=_wi(102))
    )
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["due_at"] == due.isoformat()


async def test_create_item_with_project_uses_service_project_id(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    """Regression: project_id in cache must use service-provided id, not az-project-..."""
    await adapter._cache.upsert_project(
        {
            "id": "proj-svc-1",
            "az_node_id": 9,
            "az_path": "myproj\\Backend",
            "name": "Backend",
            "parent_id": None,
            "archived": 0,
            "created_at": "2026-05-20T10:00:00Z",
            "updated_at": "2026-05-20T10:00:00Z",
        }
    )
    item = _item(project_id=ProjectId("proj-svc-1"))
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(200, json=_wi(103))
    )
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["project_id"] == "proj-svc-1"


async def test_create_item_with_done_true_patches_state(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(done=True)
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(200, json=_wi(104))
    )
    respx_mock.patch("/wit/workitems/104", name="close").mock(
        return_value=httpx.Response(200, json=_wi(104, state="Done"))
    )
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["done"] == 1
    assert row["state"] == "Done"


async def test_create_item_failed_close_still_caches_the_remote_work_item(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    """The work item exists remotely, so a failed close must not lose the cache row."""
    item = _item(done=True)
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(200, json=_wi(105))
    )
    respx_mock.patch("/wit/workitems/105", name="close").mock(
        return_value=httpx.Response(500, json={"message": "boom"})
    )
    with pytest.raises(AdapterError):
        await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None and row["done"] == 0
    with pytest.raises(ConflictError):
        await adapter.create_item(item)


async def test_create_item_duplicate_raises_conflict(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(200, json=_wi(105))
    )
    await adapter.create_item(item)
    with pytest.raises(ConflictError):
        await adapter.create_item(item)


async def test_create_item_400_raises_validation_error(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(400, json={"message": "bad"})
    )
    with pytest.raises(ValidationError):
        await adapter.create_item(item)


async def test_update_item_patches_and_caches(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(title="original")
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(200, json=_wi(106))
    )
    await adapter.create_item(item)
    updated = replace(item, title="new title", updated_at=_now())
    respx_mock.patch("/wit/workitems/106", name="update").mock(
        return_value=httpx.Response(200, json=_wi(106))
    )
    await adapter.update_item(updated)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["title"] == "new title"


async def test_update_item_toggles_done_sets_state(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(200, json=_wi(107))
    )
    await adapter.create_item(item)
    closed = replace(item, done=True, done_at=_now())
    respx_mock.patch("/wit/workitems/107", name="update").mock(
        return_value=httpx.Response(200, json=_wi(107, state="Done"))
    )
    await adapter.update_item(closed)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["done"] == 1
    assert row["state"] == "Done"


async def test_update_item_missing_raises(adapter: AzureDevOpsAdapter) -> None:
    item = _item()
    with pytest.raises(NotFoundError):
        await adapter.update_item(item)


async def test_archive_item_is_cache_only(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/wit/workitems/$Task", name="create").mock(
        return_value=httpx.Response(200, json=_wi(108))
    )
    await adapter.create_item(item)
    await adapter.archive_item(item.id)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["archived"] == 1


async def test_archive_missing_raises(adapter: AzureDevOpsAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.archive_item(ItemId(new_item_id()))
