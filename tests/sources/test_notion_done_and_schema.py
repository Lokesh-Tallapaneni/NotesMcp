"""Notion: which property means done, schema warnings, discovery retry, assignees, dates."""

from __future__ import annotations

import copy
import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.sources.notion.source import NotionSource
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_notion_source import _PAGE

_API = "https://api.notion.com"
_DB = "/v1/databases/db-123"
_QUERY = "/v1/databases/db-123/query"
_PAGE_ID = "1a2b3c-page"
# import_remote takes a real page id and keeps only pages of the configured database.
_IMPORT_ID = "11112222-3333-4444-5555-666677778888"


def _importable(page: dict[str, Any]) -> dict[str, Any]:
    return {**page, "id": _IMPORT_ID, "parent": {"type": "database_id", "database_id": "db-123"}}


_STATUS_SCHEMA: dict[str, Any] = {
    "type": "status",
    "status": {
        "options": [
            {"id": "o1", "name": "Not started"},
            {"id": "o2", "name": "In progress"},
            {"id": "o3", "name": "Shipped"},
            {"id": "o4", "name": "Done"},
        ],
        "groups": [
            {"name": "To-do", "option_ids": ["o1"]},
            {"name": "In progress", "option_ids": ["o2"]},
            {"name": "Complete", "option_ids": ["o3", "o4"]},
        ],
    },
}

_FULL_SCHEMA: dict[str, Any] = {
    "Name": {"type": "title"},
    "Body": {"type": "rich_text"},
    "Done": {"type": "checkbox"},
    "Due": {"type": "date"},
    "Assignee": {"type": "people"},
}


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache, *, user_id: str = "", zone: str = "UTC") -> NotionSource:
    settings = Settings(timezone=zone)
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    settings.notion_user_id = user_id
    return NotionSource(source_context(cache, "notion", settings))


def _page(**props: Any) -> dict[str, Any]:
    page = copy.deepcopy(_PAGE)
    page["properties"] = {**page["properties"], **props}  # type: ignore[dict-item]
    return page


async def _sync(
    cache: UnifiedCache, schema: dict[str, Any], pages: list[dict[str, Any]], **kw: Any
) -> dict[str, Any]:
    src = _source(cache, **kw)
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        mock.get(_DB).mock(return_value=Response(200, json={"properties": schema}))
        mock.post(_QUERY).mock(
            return_value=Response(200, json={"results": pages, "has_more": False})
        )
        result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok"
    rows = await cache.find_item_rows(source="notion", include_archived=True)
    return dict(rows[0])


# --- PG10: the done property ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_checkbox_named_done_is_read_as_done(cache: UnifiedCache) -> None:
    schema = {**_FULL_SCHEMA, "Billable": {"type": "checkbox"}}
    page = _page(
        Billable={"type": "checkbox", "checkbox": False},
        Done={"type": "checkbox", "checkbox": True},
    )
    row = await _sync(cache, schema, [page])
    assert row["done"] == 1


@pytest.mark.asyncio
async def test_an_unrelated_checkbox_is_not_read_as_done(cache: UnifiedCache) -> None:
    schema = {"Name": {"type": "title"}, "Billable": {"type": "checkbox"}}
    page = copy.deepcopy(_PAGE)
    page["properties"] = {
        "Name": {"type": "title", "title": [{"plain_text": "x"}]},
        "Billable": {"type": "checkbox", "checkbox": True},
    }
    row = await _sync(cache, schema, [page])
    assert row["done"] == 0


@pytest.mark.parametrize(("option", "done"), [("Done", 1), ("Shipped", 1), ("In progress", 0)])
@pytest.mark.asyncio
async def test_status_in_the_complete_group_is_read_as_done(
    cache: UnifiedCache, option: str, done: int
) -> None:
    schema = {"Name": {"type": "title"}, "Status": _STATUS_SCHEMA}
    page = _page(Status={"type": "status", "status": {"name": option}})
    del page["properties"]["Done"]
    row = await _sync(cache, schema, [page])
    assert row["done"] == done


async def _patch_body(cache: UnifiedCache, schema: dict[str, Any], *, done: bool) -> Any:
    src = _source(cache)
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        mock.get(_DB).mock(return_value=Response(200, json={"properties": schema}))
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        if done:
            await src.mark_done(external_id=_PAGE_ID, external_url=None)
        else:
            await src.mark_undone(external_id=_PAGE_ID, external_url=None)
    return json.loads(route.calls.last.request.content)


@pytest.mark.asyncio
async def test_mark_done_on_a_status_database_sets_the_done_option(cache: UnifiedCache) -> None:
    body = await _patch_body(
        cache, {"Name": {"type": "title"}, "Status": _STATUS_SCHEMA}, done=True
    )
    assert body == {"properties": {"Status": {"status": {"name": "Done"}}}}


@pytest.mark.asyncio
async def test_mark_undone_on_a_status_database_sets_the_first_to_do_option(
    cache: UnifiedCache,
) -> None:
    body = await _patch_body(
        cache, {"Name": {"type": "title"}, "Status": _STATUS_SCHEMA}, done=False
    )
    assert body == {"properties": {"Status": {"status": {"name": "Not started"}}}}


@pytest.mark.asyncio
async def test_mark_done_without_a_done_property_names_the_fix(cache: UnifiedCache) -> None:
    src = _source(cache)
    schema = {"Name": {"type": "title"}, "Billable": {"type": "checkbox"}}
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        mock.get(_DB).mock(return_value=Response(200, json={"properties": schema}))
        patch = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        with pytest.raises(AdapterError, match="'Done' checkbox"):
            await src.mark_done(external_id=_PAGE_ID, external_url=None)
    assert not patch.called


# --- PG10: connect warns about missing columns ----------------------------------------------


async def _health(cache: UnifiedCache, schema: dict[str, Any]):  # type: ignore[no-untyped-def]
    src = _source(cache)
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        mock.get("/v1/users/me").mock(return_value=Response(200, json={"id": "bot"}))
        mock.get(_DB).mock(return_value=Response(200, json={"properties": schema}))
        return await src.health_check()


@pytest.mark.asyncio
async def test_connect_warns_naming_the_missing_columns(cache: UnifiedCache) -> None:
    hc = await _health(cache, {"Name": {"type": "title"}, "Billable": {"type": "checkbox"}})
    assert hc.healthy is True
    joined = " ".join(hc.warnings)
    assert "done" in joined
    assert "due date" in joined
    assert "assignee" in joined


@pytest.mark.asyncio
async def test_connect_with_every_column_has_no_warnings(cache: UnifiedCache) -> None:
    hc = await _health(cache, _FULL_SCHEMA)
    assert hc.healthy is True
    assert hc.warnings == ()


# --- PG11: a failed schema discovery is retried ---------------------------------------------


@pytest.mark.asyncio
async def test_failed_discovery_fails_the_sync_and_is_retried(cache: UnifiedCache) -> None:
    src = _source(cache)
    page = _page(Done={"type": "checkbox", "checkbox": True})
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        db = mock.get(_DB)
        schema = Response(200, json={"properties": _FULL_SCHEMA})
        # The probe reads the same URL: probe ok, schema read and its retry fail, then both ok.
        db.side_effect = [schema, Response(502), Response(502), schema]
        mock.post(_QUERY).mock(return_value=Response(200, json={"results": [page]}))
        first = await src.sync(since=None, identity=None)
        second = await src.sync(since=None, identity=None)
    assert first.outcome == "failed"
    assert second.outcome == "ok"
    assert db.call_count == 4
    rows = await cache.find_item_rows(source="notion", include_archived=True)
    assert rows[0]["done"] == 1


@pytest.mark.asyncio
async def test_each_sync_reads_the_schema_once(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        db = mock.get(_DB).mock(return_value=Response(200, json={"properties": _FULL_SCHEMA}))
        mock.post(_QUERY).mock(return_value=Response(200, json={"results": []}))
        await src.sync(since=None, identity=None)
        await src.sync(since=None, identity=None)
    assert db.call_count == 3  # the connection probe, then one schema read a sync


# --- PG13: done_at survives a re-sync -------------------------------------------------------


@pytest.mark.asyncio
async def test_done_page_gets_done_at_and_keeps_it(cache: UnifiedCache) -> None:
    done = _page(Done={"type": "checkbox", "checkbox": True})
    first = await _sync(cache, _FULL_SCHEMA, [done])
    assert str(first["done_at"]).startswith("2026-06-02T00:00:00")
    edited = {**done, "last_edited_time": "2026-06-09T00:00:00.000Z"}
    again = await _sync(cache, _FULL_SCHEMA, [edited])
    assert again["done_at"] == first["done_at"]


@pytest.mark.asyncio
async def test_reopened_page_clears_done_at(cache: UnifiedCache) -> None:
    await _sync(cache, _FULL_SCHEMA, [_page(Done={"type": "checkbox", "checkbox": True})])
    row = await _sync(cache, _FULL_SCHEMA, [_page(Done={"type": "checkbox", "checkbox": False})])
    assert row["done_at"] is None


# --- PG16: set_assignee adds a person ------------------------------------------------------


async def _assign(cache: UnifiedCache, current: list[str], assignee: str | None) -> Any:
    src = _source(cache)
    page = _page(Assignee={"type": "people", "people": [{"id": p} for p in current]})
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        mock.get(_DB).mock(return_value=Response(200, json={"properties": _FULL_SCHEMA}))
        mock.get(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json=page))
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_assignee(external_id=_PAGE_ID, external_url=None, assignee=assignee)
    return route


@pytest.mark.asyncio
async def test_set_assignee_keeps_existing_people(cache: UnifiedCache) -> None:
    route = await _assign(cache, ["alice"], "bob")
    body = json.loads(route.calls.last.request.content)
    ids = [p["id"] for p in body["properties"]["Assignee"]["people"]]
    assert ids == ["alice", "bob"]


@pytest.mark.asyncio
async def test_set_assignee_already_present_sends_nothing(cache: UnifiedCache) -> None:
    route = await _assign(cache, ["alice"], "alice")
    assert not route.called


@pytest.mark.asyncio
async def test_set_assignee_empty_clears_everyone(cache: UnifiedCache) -> None:
    route = await _assign(cache, ["alice", "bob"], None)
    body = json.loads(route.calls.last.request.content)
    assert body["properties"]["Assignee"]["people"] == []


# --- PG20: import_remote uses the configured identity ---------------------------------------


@pytest.mark.parametrize(("user_id", "assigned"), [("notion-user-uuid-1", 1), ("someone", 0)])
@pytest.mark.asyncio
async def test_import_remote_flags_assigned_to_me(
    cache: UnifiedCache, user_id: str, assigned: int
) -> None:
    src = _source(cache, user_id=user_id)
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        mock.get(_DB).mock(return_value=Response(200, json={"properties": _FULL_SCHEMA}))
        mock.get(f"/v1/pages/{_IMPORT_ID}").mock(
            return_value=Response(200, json=_importable(_PAGE))
        )
        item_id = await src.import_remote(_IMPORT_ID)
    row = await cache.get_item_row(item_id)
    assert row is not None
    assert row["assigned_to_me"] == assigned


# --- date-only due is midnight in the display zone ------------------------------------------


@pytest.mark.asyncio
async def test_date_only_due_is_midnight_in_the_display_zone(cache: UnifiedCache) -> None:
    page = _page(Due={"type": "date", "date": {"start": "2026-07-01"}})
    row = await _sync(cache, _FULL_SCHEMA, [page], zone="Asia/Kolkata")
    due = datetime.fromisoformat(str(row["due_at"]))
    expected = datetime(2026, 7, 1, tzinfo=ZoneInfo("Asia/Kolkata"))
    assert due.tzinfo is not None
    assert due == expected


@pytest.mark.asyncio
async def test_due_with_an_offset_keeps_it(cache: UnifiedCache) -> None:
    page = _page(Due={"type": "date", "date": {"start": "2026-07-01T09:30:00.000-04:00"}})
    row = await _sync(cache, _FULL_SCHEMA, [page], zone="Asia/Kolkata")
    due = datetime.fromisoformat(str(row["due_at"]))
    assert due == datetime.fromisoformat("2026-07-01T09:30:00-04:00")


@pytest.mark.asyncio
async def test_naive_due_time_uses_the_page_time_zone(cache: UnifiedCache) -> None:
    page = _page(
        Due={
            "type": "date",
            "date": {"start": "2026-07-01T09:30:00.000", "time_zone": "Europe/Berlin"},
        }
    )
    row = await _sync(cache, _FULL_SCHEMA, [page], zone="Asia/Kolkata")
    due = datetime.fromisoformat(str(row["due_at"]))
    assert due == datetime(2026, 7, 1, 9, 30, tzinfo=ZoneInfo("Europe/Berlin"))


# --- PG8: the multi-select tags property becomes local tags ---------------------------------


async def _tag_names(cache: UnifiedCache, item_id: str) -> set[str]:
    attached = set(await cache.get_item_tag_ids(item_id))
    names = set()
    for name in ("urgent", "ops", "later"):
        tag = await cache.get_tag_by_name(name)
        if tag is not None and str(tag["id"]) in attached:
            names.add(name)
    assert len(names) == len(attached)
    return names


@pytest.mark.asyncio
async def test_sync_maps_multi_select_tags(cache: UnifiedCache) -> None:
    schema = {**_FULL_SCHEMA, "Tags": {"type": "multi_select"}}
    page = _page(
        Tags={"type": "multi_select", "multi_select": [{"name": "urgent"}, {"name": "ops"}]}
    )
    row = await _sync(cache, schema, [page])
    assert await _tag_names(cache, str(row["id"])) == {"urgent", "ops"}


@pytest.mark.asyncio
async def test_sync_without_a_tags_property_adds_no_tags(cache: UnifiedCache) -> None:
    row = await _sync(cache, _FULL_SCHEMA, [_page()])
    assert await _tag_names(cache, str(row["id"])) == set()


@pytest.mark.asyncio
async def test_import_remote_maps_multi_select_tags(cache: UnifiedCache) -> None:
    schema = {**_FULL_SCHEMA, "Tags": {"type": "multi_select"}}
    page = _page(Tags={"type": "multi_select", "multi_select": [{"name": "later"}]})
    src = _source(cache)
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        mock.get(_DB).mock(return_value=Response(200, json={"properties": schema}))
        mock.get(f"/v1/pages/{_IMPORT_ID}").mock(return_value=Response(200, json=_importable(page)))
        item_id = await src.import_remote(_IMPORT_ID)
    assert await _tag_names(cache, item_id) == {"later"}


async def test_a_column_renamed_in_notion_is_seen_by_the_next_sync(cache: UnifiedCache) -> None:
    src = _source(cache)
    old = {"Name": {"type": "title"}, "Body": {"type": "rich_text"}}
    new = {"Name": {"type": "title"}, "Notes": {"type": "rich_text"}}
    schemas = iter([old, old, new])  # the connection probe, then one read a sync
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            side_effect=lambda request: Response(200, json={"properties": next(schemas)})
        )
        mock.post(_QUERY).mock(return_value=Response(200, json={"results": [], "has_more": False}))
        await src.sync(since=None, identity=None)
        assert src._body_prop == "Body"
        await src.sync(since=None, identity=None)
    assert src._body_prop == "Notes"
