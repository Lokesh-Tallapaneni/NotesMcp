"""Settling unlisted Todoist tasks stops cleanly at the rate limit and keeps what it settled."""

from __future__ import annotations

import dataclasses
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.sources.todoist.source import TodoistSource
from tests.databases import make_cache
from tests.sources.test_todoist_source import _TASK, _sync_response
from tests.sources.test_todoist_sync_token_commit import _FakeTodoist, _source

_IDS = ("task-42", "task-43", "task-44")


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


class _TaskReads:
    """Answers each task read with the task closed; the second read of the run hits the limit."""

    def __init__(self) -> None:
        self.reads: list[str] = []
        self.limit_on_read = 2

    def __call__(self, request: httpx.Request) -> Response:
        task_id = request.url.path.rsplit("/", 1)[1]
        self.reads.append(task_id)
        if len(self.reads) == self.limit_on_read:
            return Response(429, headers={"Retry-After": "3600"})
        return Response(
            200,
            json={**_TASK, "id": task_id, "checked": True, "completed_at": "2026-06-03T08:30:00Z"},
        )


async def _open_ids(cache: UnifiedCache) -> set[str]:
    rows = await cache.find_item_rows(source="todoist", done=False, include_archived=True)
    return {str(r["external_id"]) for r in rows}


async def test_a_rate_limited_settle_is_partial_and_the_next_run_finishes_it(
    cache: UnifiedCache,
) -> None:
    fake = _FakeTodoist(
        full_syncs=[
            Response(200, json=_sync_response([{**_TASK, "id": i} for i in _IDS])),
            Response(200, json=_sync_response([])),
            Response(200, json=_sync_response([])),
        ],
        completion_in_delta=False,
    )
    reads = _TaskReads()
    now = [datetime(2026, 6, 4, 9, 0, tzinfo=UTC)]
    src: TodoistSource = _source(cache, clock=lambda: now[0])
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(side_effect=fake)
        mock.get(url__regex=re.compile(r".*/api/v1/tasks/[^/]+$")).mock(side_effect=reads)
        await src.sync(since=None, identity="user-uuid-1")
        await cache.clear_sync_checkpoints("todoist")

        stopped = await src.sync(since=None, identity="user-uuid-1")
        assert stopped.outcome == "partial"
        assert len(reads.reads) == 2, "nothing is read after the limit"
        assert await _open_ids(cache) == set(_IDS) - {reads.reads[0]}
        assert await cache.get_sync_checkpoint("todoist:sync_token") is None

        # The 429 paused Todoist for its Retry-After (an hour); a run before then asks nothing.
        asked = len(reads.reads)
        assert (await src.sync(since=None, identity="user-uuid-1")).outcome == "failed"
        assert len(reads.reads) == asked
        now[0] += timedelta(hours=1)
        finished = await src.sync(since=None, identity="user-uuid-1")
    assert finished.outcome == "ok"
    assert reads.reads.count(reads.reads[0]) == 1, "a settled task is not read again"
    assert await _open_ids(cache) == set()
    assert await cache.get_sync_checkpoint("todoist:sync_token") is not None


async def test_a_settle_stops_at_the_run_budget_and_the_next_run_finishes_it(
    cache: UnifiedCache,
) -> None:
    fake = _FakeTodoist(
        full_syncs=[
            Response(200, json=_sync_response([{**_TASK, "id": i} for i in _IDS])),
            Response(200, json=_sync_response([])),
            Response(200, json=_sync_response([])),
        ],
        completion_in_delta=False,
    )
    reads = _TaskReads()
    reads.limit_on_read = 0
    src: TodoistSource = _source(cache)
    src._settings = dataclasses.replace(src._settings, sync_max_items_per_run=2)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(side_effect=fake)
        mock.get(url__regex=re.compile(r".*/api/v1/tasks/[^/]+$")).mock(side_effect=reads)
        await src.sync(since=None, identity="user-uuid-1")
        await cache.clear_sync_checkpoints("todoist")
        stopped = await src.sync(since=None, identity="user-uuid-1")
        assert stopped.outcome == "partial"
        assert len(reads.reads) == 2
        finished = await src.sync(since=None, identity="user-uuid-1")
    assert finished.outcome == "ok"
    assert await _open_ids(cache) == set()
