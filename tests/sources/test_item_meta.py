"""Every remote source writes the raw_payload keys the cache filters read, in one shape."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.azure.source import _extract_metadata
from notesmcp.sources.github.source import _extract_issue_metadata
from notesmcp.sources.notion.source import NotionSource
from notesmcp.sources.todoist.source import _extract_task_metadata
from tests.databases import make_cache
from tests.providers._context import source_context

RESERVED = ("assignee", "state", "work_item_type")


def _reserved_bytes(meta: dict[str, Any]) -> dict[str, str]:
    return {k: json.dumps(meta[k]) for k in RESERVED if k in meta}


def test_github_keeps_its_payload() -> None:
    issue = {
        "state": "open",
        "state_reason": "reopened",
        "assignees": [{"login": "ana"}, {"login": "bo"}],
        "user": {"login": "cy"},
        "milestone": {"title": "v1"},
        "comments": 3,
    }
    meta = _extract_issue_metadata(issue)
    assert _reserved_bytes(meta) == {
        "assignee": '{"displayName": "ana", "uniqueName": "ana"}',
        "state": '"open"',
        "work_item_type": '"Issue"',
    }
    assert meta == {
        "state": "open",
        "reason": "reopened",
        "assignee": {"displayName": "ana", "uniqueName": "ana"},
        "co_assignees": ["bo"],
        "created_by": {"displayName": "cy", "uniqueName": "cy"},
        "milestone": "v1",
        "comments": 3,
        "work_item_type": "Issue",
    }


def test_github_issue_without_assignee_or_state() -> None:
    assert _extract_issue_metadata({}) == {"work_item_type": "Issue"}


def test_azure_keeps_its_payload() -> None:
    fields = {
        "System.State": "Active",
        "System.Reason": "New",
        "System.WorkItemType": "Bug",
        "System.AreaPath": "P\\A",
        "Microsoft.VSTS.Common.Priority": 2,
        "System.AssignedTo": {"displayName": "Ana", "uniqueName": "ana@example.com", "url": "u"},
        "System.CreatedBy": {"displayName": "Cy", "uniqueName": None},
    }
    meta = _extract_metadata(fields, {"rev": 7})
    assert _reserved_bytes(meta) == {
        "assignee": '{"displayName": "Ana", "uniqueName": "ana@example.com"}',
        "state": '"Active"',
        "work_item_type": '"Bug"',
    }
    assert meta == {
        "state": "Active",
        "reason": "New",
        "work_item_type": "Bug",
        "area_path": "P\\A",
        "priority": 2,
        "assignee": {"displayName": "Ana", "uniqueName": "ana@example.com"},
        "created_by": {"displayName": "Cy", "uniqueName": None},
        "revision": 7,
    }


def test_azure_assignee_with_only_a_unique_name() -> None:
    meta = _extract_metadata({"System.AssignedTo": {"uniqueName": "ana@example.com"}}, {})
    assert meta == {"assignee": {"displayName": None, "uniqueName": "ana@example.com"}}


def test_todoist_task_fields_hold_no_reserved_keys() -> None:
    task = {"priority": 4, "responsible_uid": "123", "due": {"string": "every day"}}
    assert _extract_task_metadata(task) == {
        "priority": 1,
        "due_string": "every day",
        "due": {"string": "every day", "is_recurring": False},
    }


_PAGE: dict[str, Any] = {
    "object": "page",
    "id": "page-1",
    "url": "https://www.notion.so/page-1",
    "created_time": "2026-06-01T00:00:00.000Z",
    "last_edited_time": "2026-06-02T00:00:00.000Z",
    "archived": False,
    "properties": {
        "Name": {"type": "title", "title": [{"plain_text": "Ship it"}]},
        "Owner": {
            "type": "people",
            "people": [
                {"id": "u-1", "name": "Ana Lima", "person": {"email": "ana@example.com"}},
                {"id": "u-2", "name": "Bo"},
            ],
        },
        "Stage": {"type": "status", "status": {"name": "In progress"}},
    },
}
_SCHEMA = {
    "properties": {
        "Name": {"type": "title"},
        "Owner": {"type": "people"},
        "Stage": {"type": "status"},
    }
}


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _sync_notion(cache: UnifiedCache, page: dict[str, Any], schema: dict[str, Any]) -> None:
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-1"
    src = NotionSource(source_context(cache, "notion", settings))
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-1").mock(return_value=Response(200, json=schema))
        mock.post("/v1/databases/db-1/query").mock(
            return_value=Response(200, json={"results": [page], "has_more": False})
        )
        result = await src.sync(since=None, identity="u-9")
    assert result.outcome == "ok"


async def test_a_notion_item_matches_assignee_and_state_filters(cache: UnifiedCache) -> None:
    await _sync_notion(cache, _PAGE, _SCHEMA)
    for filters in (
        {"assignee": "ana lima"},
        {"assignee": "ana@example.com"},
        {"state": "in progress"},
        {"assignee": "lima", "state": "In Progress"},
    ):
        rows = await cache.find_item_rows(source="notion", **filters)
        assert [r["title"] for r in rows] == ["Ship it"], filters
    assert await cache.find_item_rows(source="notion", assignee="bo") == []
    assert await cache.find_item_rows(source="notion", state="done") == []


async def test_a_notion_select_status_and_an_id_only_person(cache: UnifiedCache) -> None:
    page = {
        **_PAGE,
        "properties": {
            "Name": _PAGE["properties"]["Name"],
            "Owner": {"type": "people", "people": [{"id": "u-7"}]},
            "Stage": {"type": "select", "select": {"name": "Blocked"}},
        },
    }
    schema = {"properties": {**_SCHEMA["properties"], "Stage": {"type": "select"}}}
    await _sync_notion(cache, page, schema)
    [row] = await cache.find_item_rows(source="notion", state="blocked")
    assert json.loads(row["raw_payload"]) == {
        "state": "Blocked",
        "assignee": {"displayName": None, "uniqueName": "u-7"},
    }


async def test_a_notion_page_with_no_people_or_status_stores_no_payload(
    cache: UnifiedCache,
) -> None:
    page = {**_PAGE, "properties": {"Name": _PAGE["properties"]["Name"]}}
    await _sync_notion(cache, page, {"properties": {"Name": {"type": "title"}}})
    [row] = await cache.find_item_rows(source="notion")
    assert row["raw_payload"] is None
