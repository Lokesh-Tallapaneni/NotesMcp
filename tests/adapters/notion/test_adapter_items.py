"""Tests for NotionAdapter item write methods."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.notion import NotionAdapter
from notesmcp.core.errors import ConflictError, NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, ProjectId, TagId, new_item_id, new_tag_id
from notesmcp.core.models import Item

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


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


def _page(nt_id: str = "page-1", **overrides: object) -> dict:
    base: dict = {
        "id": nt_id,
        "archived": False,
        "created_time": "2026-05-20T12:00:00.000Z",
        "last_edited_time": "2026-05-20T12:00:00.000Z",
        "properties": {},
    }
    base.update(overrides)
    return base


async def _seed_item(
    adapter: NotionAdapter, respx_mock: respx.MockRouter, item: Item, nt_id: str = "page-1"
) -> None:
    """Helper: create an item via the adapter (mocking the POST)."""
    respx_mock.post("/v1/pages").mock(return_value=httpx.Response(200, json=_page(nt_id)))
    await adapter.create_item(item)


# ---------------------------------------------------------------------------
# create_item
# ---------------------------------------------------------------------------


async def test_create_item_posts_page_and_caches(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(title="hello")
    respx_mock.post("/v1/pages").mock(return_value=httpx.Response(200, json=_page("page-1")))
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["id"] == item.id
    assert row["nt_id"] == "page-1"


async def test_create_item_overlays_local_fields(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    due = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    item = _item(due_at=due)
    respx_mock.post("/v1/pages").mock(return_value=httpx.Response(200, json=_page("page-2")))
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["due_at"] == due.isoformat()


async def test_create_item_with_project_uses_service_project_id(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    """Regression: cache row project_id must use the service id, not an API-echo value."""
    proj_id = ProjectId("proj-svc-1")
    await adapter._cache.upsert_project(
        {
            "id": proj_id,
            "name": "Work",
            "parent_id": None,
            "archived": 0,
            "created_at": "2026-05-20T12:00:00+00:00",
            "updated_at": "2026-05-20T12:00:00+00:00",
        }
    )
    item = _item(project_id=proj_id)
    respx_mock.post("/v1/pages").mock(return_value=httpx.Response(200, json=_page("page-3")))
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["project_id"] == proj_id


async def test_create_item_duplicate_raises_conflict(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    await _seed_item(adapter, respx_mock, item, "page-dup")
    with pytest.raises(ConflictError):
        await adapter.create_item(item)


async def test_create_item_400_raises_validation_error(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/v1/pages").mock(return_value=httpx.Response(400, json={"message": "bad"}))
    with pytest.raises(ValidationError):
        await adapter.create_item(item)


async def test_create_item_422_raises_validation_error(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/v1/pages").mock(
        return_value=httpx.Response(422, json={"message": "unprocessable"})
    )
    with pytest.raises(ValidationError):
        await adapter.create_item(item)


async def test_create_item_unknown_tag_raises_not_found(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(tag_ids=frozenset({TagId(new_tag_id())}))
    with pytest.raises(NotFoundError):
        await adapter.create_item(item)


# ---------------------------------------------------------------------------
# update_item
# ---------------------------------------------------------------------------


async def test_update_item_patches_and_caches(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(title="original")
    await _seed_item(adapter, respx_mock, item, "page-upd")
    respx_mock.patch("/v1/pages/page-upd").mock(
        return_value=httpx.Response(200, json=_page("page-upd"))
    )
    updated = replace(item, title="new title", updated_at=_now())
    await adapter.update_item(updated)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["title"] == "new title"


async def test_update_item_missing_raises(adapter: NotionAdapter) -> None:
    item = _item()
    with pytest.raises(NotFoundError):
        await adapter.update_item(item)


# ---------------------------------------------------------------------------
# archive_item
# ---------------------------------------------------------------------------


async def test_archive_item_patches_and_marks_archived(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    await _seed_item(adapter, respx_mock, item, "page-arch")
    respx_mock.patch("/v1/pages/page-arch").mock(
        return_value=httpx.Response(200, json=_page("page-arch", archived=True))
    )
    await adapter.archive_item(item.id)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["archived"] == 1


async def test_archive_missing_raises(adapter: NotionAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.archive_item(ItemId(new_item_id()))
