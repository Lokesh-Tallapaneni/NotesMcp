"""Write-through tests for new todoist remote ops."""

from __future__ import annotations

import json

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, ValidationError
from notesmcp.providers.contract import Comment
from notesmcp.sources.todoist.source import TodoistSource
from tests.databases import make_cache
from tests.providers._context import source_context


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> TodoistSource:
    s = Settings()
    s.todoist_token = SecretStr("secret_test")
    s.todoist_user_id = "user-1"
    return TodoistSource(source_context(cache, "todoist", s))


def _ok_probe(mock: respx.MockRouter) -> None:
    mock.post("/api/v1/sync").mock(return_value=Response(200, json={"items": []}))


@pytest.mark.asyncio
async def test_add_comment_posts_to_comments_endpoint(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com") as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/comments").mock(
            return_value=Response(
                200,
                json={"id": "c1", "posted_uid": "u1", "content": "ack", "posted_at": "2026-03-01"},
            )
        )
        src._people = {"u1": "Ana"}
        posted = await src.add_comment(external_id="t-42", external_url=None, body="ack")
    body = json.loads(route.calls.last.request.content)
    assert body["task_id"] == "t-42" and body["content"] == "ack"
    assert posted == Comment(author="Ana", body="ack", created_at="2026-03-01")


@pytest.mark.asyncio
async def test_add_comment_empty_rejected(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.add_comment(external_id="t-42", external_url=None, body=" ")


@pytest.mark.asyncio
async def test_set_assignee_posts_responsible_uid(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com") as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42"})
        )
        await src.set_assignee(external_id="t-42", external_url=None, assignee="9999")
    body = json.loads(route.calls.last.request.content)
    assert body["responsible_uid"] == "9999"


@pytest.mark.asyncio
async def test_set_assignee_none_clears(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com") as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42"})
        )
        await src.set_assignee(external_id="t-42", external_url=None, assignee="")
    body = json.loads(route.calls.last.request.content)
    assert body["responsible_uid"] is None


@pytest.mark.asyncio
async def test_todoist_has_no_status_write_to_offer(cache: UnifiedCache) -> None:
    # Open and done are its only states; a status write is refused before it reaches the source.
    assert not hasattr(_make_source(cache), "set_remote_status")


@pytest.mark.asyncio
async def test_add_remote_label_appends_uniquely(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com") as mock:
        _ok_probe(mock)
        mock.get("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42", "labels": ["urgent"]})
        )
        route = mock.post("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42"})
        )
        await src.add_remote_label(external_id="t-42", external_url=None, label="ship")
    body = json.loads(route.calls.last.request.content)
    assert body["labels"] == ["urgent", "ship"]


@pytest.mark.asyncio
async def test_add_remote_label_existing_is_noop(cache: UnifiedCache) -> None:
    """Idempotent: writing an already-present label must not call POST again."""
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        mock.get("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42", "labels": ["urgent"]})
        )
        post_route = mock.post("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42"})
        )
        await src.add_remote_label(external_id="t-42", external_url=None, label="urgent")
    assert not post_route.called


@pytest.mark.asyncio
async def test_remove_remote_label_drops(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com") as mock:
        _ok_probe(mock)
        mock.get("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42", "labels": ["urgent", "ship"]})
        )
        route = mock.post("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42"})
        )
        await src.remove_remote_label(external_id="t-42", external_url=None, label="urgent")
    body = json.loads(route.calls.last.request.content)
    assert body["labels"] == ["ship"]


@pytest.mark.asyncio
async def test_remove_remote_label_absent_is_noop(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        mock.get("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42", "labels": []})
        )
        post_route = mock.post("/api/v1/tasks/t-42").mock(
            return_value=Response(200, json={"id": "t-42"})
        )
        await src.remove_remote_label(external_id="t-42", external_url=None, label="urgent")
    assert not post_route.called


@pytest.mark.asyncio
async def test_label_empty_string_rejected(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.add_remote_label(external_id="t-42", external_url=None, label="  ")
    with pytest.raises(ValidationError):
        await src.remove_remote_label(external_id="t-42", external_url=None, label="")


@pytest.mark.asyncio
async def test_comment_500_raises(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com") as mock:
        _ok_probe(mock)
        mock.post("/api/v1/comments").mock(return_value=Response(500))
        with pytest.raises(AdapterError):
            await src.add_comment(external_id="t-42", external_url=None, body="ack")
