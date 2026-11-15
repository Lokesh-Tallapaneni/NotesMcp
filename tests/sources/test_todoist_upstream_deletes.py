"""A task deleted in Todoist is removed from the cache; completed or missing ones are not."""

from __future__ import annotations

from collections import deque

import httpx
import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.todoist import TodoistSource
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
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache) -> TodoistSource:
    settings = Settings()
    settings.todoist_token = "secret_test"
    settings.todoist_user_id = "user-uuid-1"
    return TodoistSource(cache=cache, settings=settings)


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


@pytest.mark.asyncio
async def test_a_completed_task_missing_from_the_full_sync_stays(cache: UnifiedCache) -> None:
    result, _ = await _two_syncs(cache, _delta([]), Response(200, json=_sync_response([_OTHER])))
    assert result.items_deleted == 0
    assert await _external_ids(cache) == {"task-42", "task-43"}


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
