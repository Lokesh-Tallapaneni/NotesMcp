"""TodoistSource behaviours ported from the legacy adapter tests in tests/adapters/todoist."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.todoist.source import TodoistSource
from tests.providers._context import source_context
from tests.sources.test_todoist_source import _TASK, _sync_response


@pytest.fixture
async def cache(tmp_path: Any) -> AsyncIterator[UnifiedCache]:
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache) -> TodoistSource:
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    return TodoistSource(source_context(cache, "todoist", settings))


async def _sync(
    src: TodoistSource,
    items: list[dict[str, object]],
    projects: list[dict[str, object]] | None = None,
    headers: dict[str, str] | None = None,
) -> None:
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(
            return_value=Response(200, json=_sync_response(items, projects), headers=headers)
        )
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.outcome == "ok"


async def _row(cache: UnifiedCache, external_id: str = "task-42") -> dict[str, Any]:
    row = await cache.get_item_by_external(source="todoist", external_id=external_id)
    assert row is not None
    return row


async def test_status_before_any_sync_is_empty(cache: UnifiedCache) -> None:
    status = await _source(cache).sync_status()
    assert status.name == "todoist"
    assert status.items_cached == 0
    assert status.last_sync_at is None
    assert status.last_error is None


async def test_status_reports_the_rate_limit_left_after_a_sync(cache: UnifiedCache) -> None:
    src = _source(cache)
    await _sync(src, [_TASK], headers={"X-RateLimit-Remaining": "448"})
    assert (await src.sync_status()).ratelimit_remaining == 448


async def test_backend_info_names_the_backend_and_identity(cache: UnifiedCache) -> None:
    info = await _source(cache).backend_info()
    assert info == {
        "backend": "todoist",
        "identity": {"user_id": "user-uuid-1"},
        "is_remote": True,
    }


@pytest.mark.parametrize(
    ("status", "healthy", "exc_class"),
    [(200, True, None), (401, False, "ConfigError"), (503, False, "AdapterError")],
    ids=["ok", "auth-refused", "upstream-down"],
)
async def test_health_check_reflects_the_auth_probe(
    cache: UnifiedCache, status: int, healthy: bool, exc_class: str | None
) -> None:
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(status, json=_sync_response([])))
        check = await _source(cache).health_check()
    assert check.healthy is healthy
    assert check.exc_class == exc_class


@pytest.mark.parametrize(
    ("todoist_priority", "shown"),
    [(4, 1), (3, 2), (2, 3), (1, 4)],
)
async def test_priority_is_stored_inverted_in_the_metadata(
    cache: UnifiedCache, todoist_priority: int, shown: int
) -> None:
    await _sync(_source(cache), [{**_TASK, "priority": todoist_priority}])
    meta = json.loads(str((await _row(cache))["raw_payload"]))
    assert meta["priority"] == shown


async def test_priority_and_section_create_no_tags(cache: UnifiedCache) -> None:
    await _sync(_source(cache), [{**_TASK, "priority": 3, "section_id": "sec-1"}])
    assert await cache.list_tag_rows() == []


async def test_section_id_is_kept_in_the_metadata(cache: UnifiedCache) -> None:
    await _sync(_source(cache), [{**_TASK, "section_id": "sec-1"}])
    meta = json.loads(str((await _row(cache))["raw_payload"]))
    assert meta["section_id"] == "sec-1"


async def test_a_task_without_a_description_has_an_empty_body(cache: UnifiedCache) -> None:
    await _sync(_source(cache), [{**_TASK, "description": None}])
    assert (await _row(cache))["body"] == ""


async def test_a_checked_task_in_the_full_sync_is_done_at_its_completion_time(
    cache: UnifiedCache,
) -> None:
    closed = {**_TASK, "checked": True, "completed_at": "2026-05-19T13:00:00.000000Z"}
    await _sync(_source(cache), [closed])
    row = await _row(cache)
    assert row["done"] == 1
    assert str(row["done_at"]).startswith("2026-05-19T13:00")


async def test_an_archived_project_is_cached_as_archived(cache: UnifiedCache) -> None:
    project = {"id": "proj-1", "name": "Old", "is_archived": True, "is_deleted": False}
    await _sync(_source(cache), [_TASK], [project])
    (row,) = await cache.list_project_rows(source="todoist")
    assert row["archived"] == 1


async def test_a_sub_project_keeps_its_parent(cache: UnifiedCache) -> None:
    # The child is listed before its parent, as Todoist does not promise an order.
    child = {"id": "proj-2", "name": "API", "parent_id": "proj-1"}
    parent = {"id": "proj-1", "name": "Work", "parent_id": None}
    orphan = {"id": "proj-3", "name": "Lost", "parent_id": "proj-deleted"}
    await _sync(_source(cache), [_TASK], [child, parent, orphan])
    rows = {r["external_id"]: r for r in await cache.list_project_rows(source="todoist")}
    assert rows["proj-2"]["parent_id"] == rows["proj-1"]["id"]
    assert rows["proj-1"]["parent_id"] is None
    assert rows["proj-3"]["parent_id"] is None


async def test_a_subtask_is_not_a_blocking_dependency(cache: UnifiedCache) -> None:
    parent = {**_TASK, "id": "task-1", "content": "Parent"}
    sub = {**_TASK, "id": "task-2", "content": "Sub", "parent_id": "task-1"}
    await _sync(_source(cache), [parent, sub])
    sub_row = await _row(cache, "task-2")
    assert await cache.list_blockers(item_id=str(sub_row["id"])) == []


async def test_a_user_dependency_between_synced_tasks_survives_a_resync(
    cache: UnifiedCache,
) -> None:
    other = {**_TASK, "id": "task-43", "content": "Other"}
    src = _source(cache)
    await _sync(src, [_TASK, other])
    blocker, blocked = await _row(cache, "task-42"), await _row(cache, "task-43")
    await cache.add_dependency(blocker_id=str(blocker["id"]), blocked_id=str(blocked["id"]))
    await _sync(src, [_TASK, other])
    assert await cache.list_blockers(item_id=str(blocked["id"])) == [str(blocker["id"])]


async def test_a_label_dropped_upstream_is_unlinked_on_resync(cache: UnifiedCache) -> None:
    src = _source(cache)
    await _sync(src, [{**_TASK, "labels": ["bug", "urgent"]}])
    await _sync(src, [{**_TASK, "labels": ["bug"]}])
    tag_ids = await cache.get_item_tag_ids(str((await _row(cache))["id"]))
    names = {str(t["name"]) for t in await cache.list_tag_rows() if t["id"] in tag_ids}
    assert names == {"bug"}
