"""The Todoist sync token only moves forward once the run it belongs to has finished."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.clock import Clock, utc_now
from notesmcp.core.errors import AdapterError
from notesmcp.sources.todoist.source import TodoistSource
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_todoist_source import _TASK, _sync_response

_CLOSED = {**_TASK, "checked": True, "completed_at": "2026-06-03T08:30:00.000000Z"}
_OTHER = {**_TASK, "id": "task-43", "content": "Keep me"}


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache, *, clock: Clock = utc_now) -> TodoistSource:
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    return TodoistSource(source_context(cache, "todoist", settings, clock=clock))


def _delta(items: list[dict[str, object]], token: str) -> Response:
    return Response(200, json={**_sync_response(items), "sync_token": token, "full_sync": False})


class _FakeTodoist:
    """Answers like Todoist: a delta from token Tn reports what changed after Tn."""

    def __init__(self, *, full_syncs: list[Response], completion_in_delta: bool = True) -> None:
        self.full_syncs = list(full_syncs)
        self.completion_in_delta = completion_in_delta
        self.asked_from: list[str] = []

    def __call__(self, request: httpx.Request) -> Response:
        body = request.content.decode()
        # The full sync reads projects (and the user); the opening probe reads only the user.
        if "projects" in body:
            return self.full_syncs.pop(0)
        if "user" in body:
            return Response(200, json={"user": {}, "sync_token": "open-token"})
        token = body.split("sync_token=")[1].split("&")[0]
        self.asked_from.append(token)
        if token == "T1" and self.completion_in_delta:
            return _delta([_CLOSED], "T2")
        return _delta([], {"%2A": "T1", "T2": "T3"}.get(token, "T9"))


async def test_a_completion_is_not_lost_when_the_run_that_saw_it_fails(
    cache: UnifiedCache,
) -> None:
    fake = _FakeTodoist(
        full_syncs=[
            Response(200, json=_sync_response([_TASK, _OTHER])),
            Response(500, json={}),
            Response(200, json=_sync_response([_OTHER])),
        ]
    )
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(side_effect=fake)
        await src.sync(since=None, identity="user-uuid-1")
        failed = await src.sync(since=None, identity="user-uuid-1")
        assert failed.outcome == "failed"
        retried = await src.sync(since=None, identity="user-uuid-1")
    assert retried.outcome == "ok"
    assert fake.asked_from == ["%2A", "T1", "T1"]
    row = await cache.get_item_by_external(source="todoist", external_id="task-42")
    assert row is not None and row["done"] == 1


async def test_the_token_is_stored_once_the_run_succeeds(cache: UnifiedCache) -> None:
    fake = _FakeTodoist(full_syncs=[Response(200, json=_sync_response([_TASK]))])
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(side_effect=fake)
        result = await _source(cache).sync(since=None, identity="user-uuid-1")
    assert result.outcome == "ok"
    assert await cache.get_sync_checkpoint("todoist:sync_token") == "T1"


async def test_a_token_that_cannot_be_saved_fails_the_run(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing_checkpoint(key: str, checkpoint: str) -> None:
        raise AdapterError(backend="sqlite", message="disk full")

    monkeypatch.setattr(cache, "set_sync_checkpoint", failing_checkpoint)
    fake = _FakeTodoist(full_syncs=[Response(200, json=_sync_response([_TASK]))])
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(side_effect=fake)
        result = await src.sync(since=None, identity="user-uuid-1")
    assert result.outcome == "failed"
    assert src._last_error is not None and "disk full" in src._last_error
    assert await cache.get_sync_checkpoint("todoist:sync_token") is None


async def test_settling_unlisted_tasks_is_retried_after_a_failed_run(cache: UnifiedCache) -> None:
    fake = _FakeTodoist(
        full_syncs=[
            Response(200, json=_sync_response([_TASK, _OTHER])),
            Response(200, json=_sync_response([_OTHER])),
            Response(200, json=_sync_response([_OTHER])),
        ],
        completion_in_delta=False,
    )
    src = _source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(side_effect=fake)
        fetch = mock.get("/api/v1/tasks/task-42")
        fetch.side_effect = [
            Response(500, json={}),
            Response(500, json={}),
            Response(200, json=_CLOSED),
        ]
        await src.sync(since=None, identity="user-uuid-1")
        await cache.clear_sync_checkpoints("todoist")
        failed = await src.sync(since=None, identity="user-uuid-1")
        assert failed.outcome == "failed"
        retried = await src.sync(since=None, identity="user-uuid-1")
    assert retried.outcome == "ok"
    row = await cache.get_item_by_external(source="todoist", external_id="task-42")
    assert row is not None and row["done"] == 1


async def test_with_a_token_only_the_changed_tasks_are_downloaded(cache: UnifiedCache) -> None:
    """A run with a usable token reads tasks from the delta, never the whole task list."""
    edited = {**_OTHER, "content": "Keep me, edited"}
    full_bodies: list[str] = []

    def answer(request: httpx.Request) -> Response:
        body = request.content.decode()
        if "projects" in body:
            full_bodies.append(body)
            return Response(
                200, json=_sync_response([_TASK, _OTHER if len(full_bodies) == 1 else edited])
            )
        if "user" in body:
            return Response(200, json={"user": {}, "sync_token": "open-token"})
        token = body.split("sync_token=")[1].split("&")[0]
        return _delta([edited] if token == "T1" else [], "T1" if token == "%2A" else "T2")

    now = [datetime(2026, 6, 3, 9, tzinfo=UTC)]
    src = _source(cache, clock=lambda: now[0])
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(side_effect=answer)
        await src.sync(since=None, identity="user-uuid-1")
        second = await src.sync(since=None, identity="user-uuid-1")
        # Every few hours the whole list is read again, in case a delta missed something.
        now[0] += timedelta(hours=7)
        await src.sync(since=None, identity="user-uuid-1")
    assert second.outcome == "ok"
    assert ["items" in b for b in full_bodies] == [True, False, True]
    row = await cache.get_item_by_external(source="todoist", external_id="task-43")
    assert row is not None and row["title"] == "Keep me, edited"
    kept = await cache.get_item_by_external(source="todoist", external_id="task-42")
    assert kept is not None and kept["done"] == 0
    assert await cache.get_sync_checkpoint("todoist:sync_token") == "T2"
