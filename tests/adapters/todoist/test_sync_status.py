"""Tests for TodoistAdapter.sync_status() diagnostic helper."""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.todoist import TodoistAdapter

pytestmark = pytest.mark.asyncio


async def test_sync_status_reports_empty_cache(adapter: TodoistAdapter) -> None:
    status = await adapter.sync_status()
    assert status["backend"] == "todoist"
    assert status["items_cached"] == 0
    assert status["projects_cached"] == 0
    assert status["labels_cached"] == 0
    assert status["last_sync_at"] is None
    assert status["sync_token"] is None


async def test_sync_status_reports_rate_limit_after_call(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync", name="post").mock(
        return_value=httpx.Response(
            200,
            json={
                "sync_token": "t1",
                "full_sync": False,
                "items": [],
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": {},
                "sync_status": {},
            },
            headers={"X-RateLimit-Remaining": "448"},
        )
    )
    await adapter.sync()
    status = await adapter.sync_status()
    assert status["ratelimit_remaining"] == 448


async def test_sync_status_counts_after_sync(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync", name="post").mock(
        return_value=httpx.Response(
            200,
            json={
                "sync_token": "t1",
                "full_sync": False,
                "items": [
                    {
                        "id": "td-1",
                        "content": "t",
                        "description": "",
                        "checked": False,
                        "completed_at": None,
                        "due": None,
                        "project_id": None,
                        "priority": 1,
                        "added_at": "2026-05-19T12:00:00.000000Z",
                        "updated_at": "2026-05-19T12:00:00.000000Z",
                        "section_id": None,
                        "parent_id": None,
                        "labels": [],
                    }
                ],
                "projects": [
                    {
                        "id": "tp-1",
                        "name": "P1",
                        "parent_id": None,
                        "is_archived": False,
                        "added_at": "2026-05-19T12:00:00.000000Z",
                        "updated_at": "2026-05-19T12:00:00.000000Z",
                    }
                ],
                "labels": [{"id": "tl-1", "name": "bug"}],
                "sections": [],
                "temp_id_mapping": {},
                "sync_status": {},
            },
        )
    )
    await adapter.sync()
    status = await adapter.sync_status()
    assert status["items_cached"] == 1
    assert status["projects_cached"] == 1
    assert status["labels_cached"] == 1
    assert status["last_sync_at"] is not None
    assert status["sync_token"] == "t1"
