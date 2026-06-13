"""Tests for NotionAdapter.sync_status() diagnostic helper."""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.notion import NotionAdapter

pytestmark = pytest.mark.asyncio


async def test_sync_status_reports_empty_cache(adapter: NotionAdapter) -> None:
    status = await adapter.sync_status()
    assert status["backend"] == "notion"
    assert status["database_id"] == "db123"
    assert status["items_cached"] == 0
    assert status["projects_cached"] == 0
    assert status["tags_cached"] == 0
    assert status["last_sync_at"] is None


async def test_sync_status_after_sync(adapter: NotionAdapter, respx_mock: respx.MockRouter) -> None:
    respx_mock.post("/v1/databases/db123/query").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "page-1",
                        "last_edited_time": "2026-05-20T10:00:00.000Z",
                        "properties": {
                            "Name": {
                                "id": "title",
                                "type": "title",
                                "title": [{"plain_text": "Test item"}],
                            },
                            "Body": {"id": "b", "type": "rich_text", "rich_text": []},
                            "Done": {"id": "d", "type": "checkbox", "checkbox": False},
                            "Tags": {"id": "t", "type": "multi_select", "multi_select": []},
                            "Project": {"id": "p", "type": "select", "select": None},
                            "Due": {"id": "u", "type": "date", "date": None},
                        },
                        "created_time": "2026-05-20T09:00:00.000Z",
                    }
                ],
                "has_more": False,
            },
        )
    )
    await adapter.sync()
    status = await adapter.sync_status()
    assert status["items_cached"] == 1
    assert status["last_sync_at"] is not None


async def test_sync_status_no_api_call(adapter: NotionAdapter) -> None:
    # No additional HTTP routes registered — must not raise.
    status = await adapter.sync_status()
    assert status["backend"] == "notion"
