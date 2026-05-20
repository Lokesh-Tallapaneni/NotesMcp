"""Tests for NotionAdapter.sync() and _apply_page()."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.notion import NotionAdapter
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import Item, ItemQuery

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


def _item(**overrides: object) -> Item:
    base: dict = dict(
        id=new_item_id(), title="t", body="", is_task=True, done=False,
        done_at=None, due_at=None, snoozed_until=None, project_id=None,
        tag_ids=frozenset(), created_at=_now(), updated_at=_now(), archived=False,
    )
    base.update(overrides)
    return Item(**base)


def _page(
    nt_id: str = "page-1",
    *,
    title: str = "hello",
    archived: bool = False,
    project: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    title_prop = {
        "title": [{"plain_text": title, "text": {"content": title}}]
    }
    project_prop = (
        {"select": {"name": project}} if project else {"select": None}
    )
    tags_prop = {
        "multi_select": [{"name": t} for t in (tags or [])]
    }
    return {
        "id": nt_id,
        "archived": archived,
        "created_time": "2026-05-20T12:00:00.000Z",
        "last_edited_time": "2026-05-20T12:00:00.000Z",
        "properties": {
            "Name": title_prop,
            "Body": {"rich_text": [{"plain_text": "", "text": {"content": ""}}]},
            "Done": {"checkbox": False},
            "Project": project_prop,
            "Tags": tags_prop,
            "Due": {"date": None},
        },
    }


def _query_response(pages: list[dict]) -> httpx.Response:
    return httpx.Response(200, json={"results": pages, "has_more": False})


async def test_first_sync_pulls_pages(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    pages = [_page("p1", title="First"), _page("p2", title="Second")]
    respx_mock.post("/v1/databases/db123/query").mock(
        return_value=_query_response(pages)
    )
    await adapter.sync()
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 2


async def test_sync_materializes_project(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/v1/databases/db123/query").mock(
        return_value=_query_response([_page("p1", project="Work")])
    )
    await adapter.sync()
    projects = await adapter.list_projects()
    assert any(p.name == "Work" for p in projects)
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 1
    assert items[0].project_id is not None


async def test_sync_materializes_tags(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/v1/databases/db123/query").mock(
        return_value=_query_response([_page("p1", tags=["bug", "urgent"])])
    )
    await adapter.sync()
    tags = await adapter.list_tags()
    assert len(tags) == 2
    items = await adapter.find_items(ItemQuery())
    assert len(items[0].tag_ids) == 2


async def test_sync_archived_round_trips(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/v1/databases/db123/query").mock(
        return_value=_query_response([_page("p1", archived=True)])
    )
    await adapter.sync()
    rows = await adapter._cache.find_item_rows(include_archived=True)
    assert len(rows) == 1
    assert rows[0]["archived"] == 1


async def test_second_sync_sends_last_edited_filter(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    captured_bodies: list[dict] = []

    def _capture(request: httpx.Request, **kwargs: object) -> httpx.Response:
        captured_bodies.append(json.loads(request.content))
        return _query_response([])

    respx_mock.post("/v1/databases/db123/query").mock(side_effect=_capture)

    await adapter.sync()  # first sync — no filter
    await adapter.sync()  # second sync — must include filter

    assert len(captured_bodies) == 2
    second = captured_bodies[1]
    assert "filter" in second
    assert "last_edited_time" in second["filter"]
    assert "on_or_after" in second["filter"]["last_edited_time"]


async def test_sync_preserves_snoozed_until(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    # Create an item so cache has an nt_id mapping.
    item = _item(title="snoozable")
    respx_mock.post("/v1/pages").mock(
        return_value=httpx.Response(200, json=_page("p-snooze"))
    )
    await adapter.create_item(item)

    # Directly stamp snoozed_until on the cached row.
    snooze_ts = "2026-06-01T08:00:00+00:00"
    existing_row = await adapter._cache.get_item_row(item.id)
    assert existing_row is not None
    existing_row["snoozed_until"] = snooze_ts
    await adapter._cache.upsert_item(existing_row)

    # Sync returns the same page — snoozed_until must survive.
    respx_mock.post("/v1/databases/db123/query").mock(
        return_value=_query_response([_page("p-snooze", title="snoozable")])
    )
    await adapter.sync()

    refreshed = await adapter._cache.get_item_row(item.id)
    assert refreshed is not None
    assert refreshed["snoozed_until"] == snooze_ts
