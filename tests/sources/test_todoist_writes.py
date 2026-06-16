"""Remote write-through tests for TodoistSource."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.sources.todoist import TodoistSource


@pytest.fixture
async def cache(tmp_path):
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> TodoistSource:
    settings = Settings()
    settings.todoist_token = "secret_test"
    settings.todoist_user_id = "user-uuid-1"
    return TodoistSource(cache=cache, settings=settings)


def _ok_probe(mock: respx.MockRouter) -> None:
    mock.post("/api/v1/sync").mock(return_value=Response(200, json={"items": []}))


@pytest.mark.asyncio
async def test_mark_done_posts_close(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/tasks/task-42/close").mock(return_value=Response(204))
        await src.mark_done(external_id="task-42", external_url=None)
    assert route.called


@pytest.mark.asyncio
async def test_mark_undone_posts_reopen(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/tasks/task-42/reopen").mock(return_value=Response(204))
        await src.mark_undone(external_id="task-42", external_url=None)
    assert route.called


@pytest.mark.asyncio
async def test_set_due_posts_due_datetime(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    when = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/tasks/task-42").mock(return_value=Response(200, json={}))
        await src.set_due(external_id="task-42", external_url=None, due_at=when)
    body = json.loads(route.calls.last.request.content.decode())
    assert body["due_datetime"].startswith("2026-07-01")


@pytest.mark.asyncio
async def test_set_due_clear_uses_null_not_nl(cache: UnifiedCache) -> None:
    """Clearing a due date uses Todoist's documented null-clear semantics.

    Regression: the previous implementation passed `due_string="no date"`,
    which relies on Todoist's NLP. The documented path is explicit nulls.
    """
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/tasks/task-42").mock(return_value=Response(200, json={}))
        await src.set_due(external_id="task-42", external_url=None, due_at=None)
    body = json.loads(route.calls.last.request.content.decode())
    assert body["due_date"] is None
    assert body["due_datetime"] is None
    assert body["due_string"] is None
    assert "no date" not in (body.get("due_string") or "")


@pytest.mark.asyncio
async def test_http_400_raises_adapter_error(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        mock.post("/api/v1/tasks/task-42/close").mock(return_value=Response(400))
        with pytest.raises(AdapterError) as ei:
            await src.mark_done(external_id="task-42", external_url=None)
    assert ei.value.backend == "todoist"
