from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.providers.contract import SyncResult
from notesmcp.sources.todoist.source import TodoistSource
from tests.databases import make_cache
from tests.providers._context import source_context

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


def _sync_response(
    items: list[dict[str, object]],
    projects: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "sync_token": "next-token",
        "full_sync": True,
        "items": items,
        "projects": projects or [],
        "labels": [],
        "sections": [],
        "temp_id_mapping": {},
        "sync_status": {},
    }


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_todoist_sync_upserts_assigned_to_me(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    src = TodoistSource(source_context(cache, "todoist", settings))
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response([_TASK])))
        result = await src.sync(since=None, identity="user-uuid-1")
    assert isinstance(result, SyncResult)
    assert result.outcome == "ok"
    assert result.items_upserted == 1
    rows = await cache.find_item_rows(source="todoist")
    assert len(rows) == 1
    assert rows[0]["external_id"] == "task-42"
    assert rows[0]["assigned_to_me"] == 1
    assert rows[0]["title"] == "Hello"
    assert rows[0]["body"] == "World"
    assert rows[0]["external_url"] == "https://app.todoist.com/app/task/task-42"
    assert rows[0]["is_task"] == 1
    assert rows[0]["done"] == 0


@pytest.mark.asyncio
async def test_todoist_sync_not_assigned_marks_zero(cache: UnifiedCache) -> None:
    # Personal Todoist accounts have null responsible_uid; the source must
    # treat that as "not assigned" rather than crashing.
    task = {**_TASK, "responsible_uid": None}
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    src = TodoistSource(source_context(cache, "todoist", settings))
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response([task])))
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.outcome == "ok"
    rows = await cache.find_item_rows(source="todoist")
    assert len(rows) == 1
    assert rows[0]["assigned_to_me"] == 0


@pytest.mark.asyncio
async def test_todoist_sync_emits_projects_and_maps_task_project_id(cache: UnifiedCache) -> None:
    """Projects come in alongside items; tasks get the matching internal id."""
    project = {
        "id": "proj-100",
        "name": "Inbox",
        "is_archived": False,
        "is_deleted": False,
    }
    task = {**_TASK, "project_id": "proj-100"}
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    src = TodoistSource(source_context(cache, "todoist", settings))
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(
            return_value=Response(200, json=_sync_response([task], [project]))
        )
        await src.sync(since=None, identity="user-uuid-1")
    projects = await cache.list_project_rows(source="todoist")
    assert len(projects) == 1
    assert projects[0]["external_id"] == "proj-100"
    assert projects[0]["name"] == "Inbox"
    rows = await cache.find_item_rows(source="todoist")
    assert rows[0]["project_id"] == projects[0]["id"]


@pytest.mark.asyncio
async def test_todoist_sync_extracts_priority_and_labels(cache: UnifiedCache) -> None:
    """Priority gets inverted to UI semantics; labels become tags."""
    import json as _json

    # Todoist's priority 4 is highest urgency; UI expects P1 highest.
    task = {**_TASK, "priority": 4, "labels": ["urgent", "blocked", "  "]}
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    src = TodoistSource(source_context(cache, "todoist", settings))
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response([task])))
        await src.sync(since=None, identity="user-uuid-1")
    rows = await cache.find_item_rows(source="todoist")
    meta = _json.loads(str(rows[0]["raw_payload"]))
    assert meta["priority"] == 1  # 4 inverted to P1
    item_tags = await cache.get_item_tag_ids(str(rows[0]["id"]))
    assert len(item_tags) == 2
    names = sorted(t["name"] for t in await cache.list_tag_rows())
    assert names == ["blocked", "urgent"]


@pytest.mark.asyncio
async def test_todoist_sync_skips_deleted_projects(cache: UnifiedCache) -> None:
    project = {"id": "proj-1", "name": "Gone", "is_deleted": True}
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    src = TodoistSource(source_context(cache, "todoist", settings))
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(
            return_value=Response(200, json=_sync_response([_TASK], [project]))
        )
        await src.sync(since=None, identity="user-uuid-1")
    assert await cache.list_project_rows(source="todoist") == []


async def _sync_items(cache: UnifiedCache, items: list[dict[str, object]]) -> None:
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    src = TodoistSource(source_context(cache, "todoist", settings))
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response(items)))
        result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok"


async def test_todoist_subtask_nests_under_parent(cache: UnifiedCache) -> None:
    parent = {**_TASK, "id": "task-1", "content": "Parent"}
    sub = {**_TASK, "id": "task-2", "content": "Sub", "parent_id": "task-1"}
    await _sync_items(cache, [sub, parent])
    parent_row = await cache.get_item_by_external(source="todoist", external_id="task-1")
    sub_row = await cache.get_item_by_external(source="todoist", external_id="task-2")
    assert parent_row is not None and sub_row is not None
    assert sub_row["parent_item_id"] == parent_row["id"]
    assert parent_row["is_placeholder"] == 0
    assert parent_row["parent_item_id"] is None


async def test_todoist_subtask_with_unsynced_parent_gets_placeholder(cache: UnifiedCache) -> None:
    sub = {**_TASK, "id": "task-2", "content": "Sub", "parent_id": "task-missing"}
    await _sync_items(cache, [sub])
    ghost = await cache.get_item_by_external(source="todoist", external_id="task-missing")
    assert ghost is not None and ghost["is_placeholder"] == 1
    sub_row = await cache.get_item_by_external(source="todoist", external_id="task-2")
    assert sub_row is not None and sub_row["parent_item_id"] == ghost["id"]


async def test_todoist_resync_clears_parent_when_task_is_promoted(cache: UnifiedCache) -> None:
    parent = {**_TASK, "id": "task-1", "content": "Parent"}
    sub = {**_TASK, "id": "task-2", "content": "Sub", "parent_id": "task-1"}
    await _sync_items(cache, [parent, sub])
    await _sync_items(cache, [parent, {**sub, "parent_id": None}])
    sub_row = await cache.get_item_by_external(source="todoist", external_id="task-2")
    assert sub_row is not None and sub_row["parent_item_id"] is None


def _zoned_source(cache: UnifiedCache, zone: str) -> TodoistSource:
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    settings.timezone = zone
    return TodoistSource(source_context(cache, "todoist", settings))


@pytest.mark.parametrize(
    ("due", "stored"),
    [
        ({"date": "2026-07-01", "timezone": None}, "2026-06-30T18:30:00+00:00"),
        ({"date": "2026-07-01T09:00:00", "timezone": None}, "2026-07-01T03:30:00+00:00"),
        (
            {"date": "2026-07-01T09:00:00", "timezone": "America/New_York"},
            "2026-07-01T13:00:00+00:00",
        ),
        (
            {"date": "2026-07-01T09:00:00Z", "timezone": "Europe/Berlin"},
            "2026-07-01T09:00:00+00:00",
        ),
    ],
    ids=["date-only", "floating", "floating-in-due-zone", "fixed-utc"],
)
@pytest.mark.asyncio
async def test_todoist_due_is_read_in_its_zone(
    cache: UnifiedCache, due: dict[str, object], stored: str
) -> None:
    src = _zoned_source(cache, "Asia/Kolkata")
    task = {**_TASK, "due": {**due, "string": "x", "is_recurring": False}}
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response([task])))
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.outcome == "ok"
    rows = await cache.find_item_rows(source="todoist")
    assert rows[0]["due_at"] == stored


@pytest.mark.asyncio
async def test_todoist_due_with_an_unknown_zone_fails_the_sync(cache: UnifiedCache) -> None:
    src = _zoned_source(cache, "UTC")
    task = {**_TASK, "due": {"date": "2026-07-01T09:00:00", "timezone": "Mars/Olympus"}}
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response([task])))
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.outcome == "failed"
    assert await cache.find_item_rows(source="todoist") == []


@pytest.mark.parametrize(
    ("typed", "sent"),
    [
        ("milk", "milk"),
        ("R&D | ops", r"R\&D \| ops"),
        ("!urgent (soon), later", r"\!urgent \(soon\)\, later"),
        ("back\\slash", r"back\\slash"),
    ],
)
def test_search_words_are_escaped_in_the_filter(typed: str, sent: str) -> None:
    from notesmcp.sources.todoist.source import _filter_literal

    assert _filter_literal(typed) == sent
