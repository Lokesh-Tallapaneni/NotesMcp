"""Todoist upstream changes: deletions remove items, completions mark them done."""

from __future__ import annotations

from collections import deque

import httpx
import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.todoist.source import TodoistSource
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_todoist_source import _TASK, _sync_response

# The first sync opens the client, which checks the token with a user request.
_OPEN = Response(200, json={"user": {}, "sync_token": "open-token"})
_OTHER = {**_TASK, "id": "task-43", "content": "Keep me"}


def _in_order(*responses: Response):  # type: ignore[no-untyped-def]
    """Answer successive requests with ``responses`` (one per call, whatever the router does)."""
    queue = deque(responses)

    def answer(_request: httpx.Request) -> Response:
        return queue.popleft()

    return answer


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache) -> TodoistSource:
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    return TodoistSource(source_context(cache, "todoist", settings))


def _delta(items: list[dict[str, object]], token: str = "delta-token") -> Response:
    return Response(200, json={**_sync_response(items), "sync_token": token, "full_sync": False})


async def _external_ids(cache: UnifiedCache) -> set[str]:
    rows = await cache.find_item_rows(source="todoist", include_archived=True)
    return {str(r["external_id"]) for r in rows}


async def _two_syncs(cache: UnifiedCache, second_delta: Response, second_full: Response):  # type: ignore[no-untyped-def]
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        route = mock.post("/api/v1/sync")
        route.side_effect = _in_order(
            _OPEN,
            _delta([]),  # first run: token "*" tells nothing about deletions
            Response(200, json=_sync_response([_TASK, _OTHER])),
            second_delta,
            second_full,
        )
        await src.sync(since=None, identity="user-uuid-1")
        result = await src.sync(since=None, identity="user-uuid-1")
    return result, route


@pytest.mark.asyncio
async def test_a_task_deleted_upstream_is_removed(cache: UnifiedCache) -> None:
    deleted = {**_TASK, "is_deleted": True}
    result, _ = await _two_syncs(
        cache, _delta([deleted]), Response(200, json=_sync_response([_OTHER]))
    )
    assert result.outcome == "ok"
    assert result.items_deleted == 1
    assert await _external_ids(cache) == {"task-43"}


@pytest.mark.asyncio
async def test_the_second_sync_asks_from_the_stored_token(cache: UnifiedCache) -> None:
    _, route = await _two_syncs(
        cache, _delta([]), Response(200, json=_sync_response([_TASK, _OTHER]))
    )
    bodies = [call.request.content.decode() for call in route.calls]
    assert "sync_token=%2A" in bodies[1]
    assert "sync_token=delta-token" in bodies[3]


@pytest.mark.asyncio
async def test_the_first_sync_never_removes_anything(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(
            side_effect=_in_order(
                _OPEN,
                _delta([{**_TASK, "is_deleted": True}]),
                Response(200, json=_sync_response([_TASK])),
            )
        )
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.items_deleted == 0
    assert await _external_ids(cache) == {"task-42"}


_COMPLETED_AT = "2026-06-03T08:30:00.000000Z"
_CLOSED = {**_TASK, "checked": True, "completed_at": _COMPLETED_AT}


async def _row(cache: UnifiedCache, external_id: str) -> dict[str, object]:
    row = await cache.get_item_by_external(source="todoist", external_id=external_id)
    assert row is not None
    return row


@pytest.mark.asyncio
async def test_a_task_completed_upstream_is_done_after_the_delta(cache: UnifiedCache) -> None:
    result, _ = await _two_syncs(
        cache, _delta([_CLOSED]), Response(200, json=_sync_response([_OTHER]))
    )
    assert result.outcome == "ok"
    assert result.items_deleted == 0
    row = await _row(cache, "task-42")
    assert row["done"] == 1
    assert str(row["done_at"]).startswith("2026-06-03T08:30")
    assert (await _row(cache, "task-43"))["done"] == 0


@pytest.mark.asyncio
async def test_an_open_task_in_the_delta_stays_open(cache: UnifiedCache) -> None:
    edited = {**_TASK, "content": "Edited"}
    await _two_syncs(cache, _delta([edited]), Response(200, json=_sync_response([edited, _OTHER])))
    row = await _row(cache, "task-42")
    assert row["done"] == 0
    assert row["done_at"] is None


async def _full_sync_then_missing(cache: UnifiedCache, fetched: Response):  # type: ignore[no-untyped-def]
    """Cache task-42 open, then a run with no stored token whose full sync no longer lists it."""
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").side_effect = _in_order(
            _OPEN,
            _delta([]),
            Response(200, json=_sync_response([_TASK, _OTHER])),
            _delta([]),
            Response(200, json=_sync_response([_OTHER])),
        )
        fetch = mock.get("/api/v1/tasks/task-42").mock(return_value=fetched)
        await src.sync(since=None, identity="user-uuid-1")
        await cache.clear_sync_checkpoints("todoist")
        result = await src.sync(since=None, identity="user-uuid-1")
    return result, fetch


@pytest.mark.asyncio
async def test_a_full_sync_learns_a_completion_it_does_not_list(cache: UnifiedCache) -> None:
    result, fetch = await _full_sync_then_missing(cache, Response(200, json=_CLOSED))
    assert result.outcome == "ok"
    assert fetch.call_count == 1
    row = await _row(cache, "task-42")
    assert row["done"] == 1
    assert str(row["done_at"]).startswith("2026-06-03T08:30")


@pytest.mark.asyncio
async def test_a_full_sync_removes_a_missing_task_todoist_no_longer_has(
    cache: UnifiedCache,
) -> None:
    result, _ = await _full_sync_then_missing(cache, Response(404, json={}))
    assert result.items_deleted == 1
    assert await _external_ids(cache) == {"task-43"}


@pytest.mark.asyncio
async def test_a_full_sync_fails_when_a_missing_task_cannot_be_read(cache: UnifiedCache) -> None:
    result, _ = await _full_sync_then_missing(cache, Response(403, json={}))
    assert result.outcome == "failed"
    assert (await _row(cache, "task-42"))["done"] == 0


@pytest.mark.asyncio
async def test_a_sync_from_a_stored_token_fetches_no_single_task(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").side_effect = _in_order(
            _OPEN,
            _delta([]),
            Response(200, json=_sync_response([_TASK, _OTHER])),
            _delta([_CLOSED]),
            Response(200, json=_sync_response([_OTHER])),
            _delta([]),
            Response(200, json=_sync_response([_OTHER])),
        )
        fetch = mock.get("/api/v1/tasks/task-42").mock(return_value=Response(200, json=_CLOSED))
        for _ in range(3):
            await src.sync(since=None, identity="user-uuid-1")
    assert not fetch.called
    assert (await _row(cache, "task-42"))["done"] == 1


@pytest.mark.asyncio
async def test_a_later_sync_keeps_the_completion_time(cache: UnifiedCache) -> None:
    no_time = {**_CLOSED, "completed_at": None}
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").side_effect = _in_order(
            _OPEN,
            _delta([]),
            Response(200, json=_sync_response([_TASK])),
            _delta([_CLOSED]),
            Response(200, json=_sync_response([])),
            _delta([no_time]),
            Response(200, json=_sync_response([])),
        )
        for _ in range(3):
            await src.sync(since=None, identity="user-uuid-1")
    assert str((await _row(cache, "task-42"))["done_at"]).startswith("2026-06-03T08:30")


@pytest.mark.asyncio
async def test_a_rejected_sync_token_falls_back_to_a_full_sync_once(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        route = mock.post("/api/v1/sync")
        route.side_effect = _in_order(
            _OPEN,
            _delta([]),
            Response(200, json=_sync_response([_TASK])),
            Response(400, json={"error": "Invalid sync token", "error_tag": "INVALID_SYNC_TOKEN"}),
            _delta([], token="fresh-token"),
            Response(200, json=_sync_response([_TASK])),
        )
        await src.sync(since=None, identity="user-uuid-1")
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.outcome == "ok"
    bodies = [call.request.content.decode() for call in route.calls]
    assert "sync_token=delta-token" in bodies[3]
    assert "sync_token=%2A" in bodies[4]
    assert await cache.get_sync_checkpoint("todoist:sync_token") == "fresh-token"


@pytest.mark.asyncio
async def test_a_full_sync_that_is_also_refused_fails_loudly(cache: UnifiedCache) -> None:
    src = _source(cache)
    refused = Response(400, json={"error": "Invalid sync token"})
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        route = mock.post("/api/v1/sync")
        route.side_effect = _in_order(
            _OPEN,
            _delta([]),
            Response(200, json=_sync_response([_TASK])),
            refused,
            refused,
        )
        await src.sync(since=None, identity="user-uuid-1")
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.outcome == "failed"
    assert route.call_count == 5
    assert await cache.get_sync_checkpoint("todoist:sync_token") is None


@pytest.mark.asyncio
async def test_an_unknown_deleted_id_removes_nothing(cache: UnifiedCache) -> None:
    ghost = {**_TASK, "id": "never-cached", "is_deleted": True}
    result, _ = await _two_syncs(
        cache, _delta([ghost]), Response(200, json=_sync_response([_TASK, _OTHER]))
    )
    assert result.items_deleted == 0
    assert await _external_ids(cache) == {"task-42", "task-43"}


@pytest.mark.asyncio
async def test_a_failed_delta_leaves_the_cache_alone(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        route = mock.post("/api/v1/sync")
        route.side_effect = _in_order(
            _OPEN,
            _delta([]),
            Response(200, json=_sync_response([_TASK])),
            Response(500, json={}),
        )
        await src.sync(since=None, identity="user-uuid-1")
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.outcome == "failed"
    assert await _external_ids(cache) == {"task-42"}
