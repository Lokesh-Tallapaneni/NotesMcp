from __future__ import annotations

import pytest
import respx
from httpx import Response

from notesmcp.aggregator.provider import SyncResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.todoist import TodoistSource

# Todoist Sync API v1 item shape — fields mirror the legacy adapter's
# fixture (`tests/adapters/todoist/test_sync.py`). Assignment in Todoist
# shared projects is carried by `responsible_uid`; on personal/non-shared
# projects it is null.
_TASK: dict[str, object] = {
    "id": "task-42",
    "content": "Hello",
    "description": "World",
    "checked": False,
    "completed_at": None,
    "due": None,
    "project_id": None,
    "priority": 1,
    "added_at": "2026-06-01T00:00:00.000000Z",
    "updated_at": "2026-06-02T00:00:00.000000Z",
    "section_id": None,
    "parent_id": None,
    "labels": [],
    "responsible_uid": "user-uuid-1",
    "is_deleted": False,
}


def _sync_response(items: list[dict[str, object]]) -> dict[str, object]:
    return {
        "sync_token": "next-token",
        "full_sync": True,
        "items": items,
        "projects": [],
        "labels": [],
        "sections": [],
        "temp_id_mapping": {},
        "sync_status": {},
    }


@pytest.fixture
async def cache(tmp_path):
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_todoist_sync_upserts_assigned_to_me(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.todoist_token = "secret_test"
    settings.todoist_user_id = "user-uuid-1"
    src = TodoistSource(cache=cache, settings=settings)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response([_TASK])))
        result = await src.sync(since=None, identity="user-uuid-1")
    assert isinstance(result, SyncResult)
    assert result.outcome == "ok"
    assert result.items_upserted == 1
    rows = await cache.find_items_raw(source="todoist")
    assert len(rows) == 1
    assert rows[0]["external_id"] == "task-42"
    assert rows[0]["assigned_to_me"] == 1
    assert rows[0]["title"] == "Hello"
    assert rows[0]["body"] == "World"
    assert rows[0]["external_url"] == "https://todoist.com/showTask?id=task-42"
    assert rows[0]["is_task"] == 1
    assert rows[0]["done"] == 0


@pytest.mark.asyncio
async def test_todoist_sync_not_assigned_marks_zero(cache: UnifiedCache) -> None:
    # Personal Todoist accounts have null responsible_uid; the source must
    # treat that as "not assigned" rather than crashing.
    task = {**_TASK, "responsible_uid": None}
    settings = Settings()
    settings.todoist_token = "secret_test"
    settings.todoist_user_id = "user-uuid-1"
    src = TodoistSource(cache=cache, settings=settings)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response([task])))
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.outcome == "ok"
    rows = await cache.find_items_raw(source="todoist")
    assert len(rows) == 1
    assert rows[0]["assigned_to_me"] == 0
