"""Todoist lists a project's collaborators and notifies the people a comment mentions."""

from __future__ import annotations

import json

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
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


def _probe(mock: respx.MockRouter) -> None:
    mock.post("/api/v1/sync").mock(return_value=Response(200, json={"items": []}))


async def test_list_people_follows_cursor(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _probe(mock)
        mock.get("/api/v1/projects/p1/collaborators", params={"limit": "200", "cursor": "n2"}).mock(
            return_value=Response(
                200, json={"results": [{"id": "12", "name": "Mira"}], "next_cursor": None}
            )
        )
        mock.get("/api/v1/projects/p1/collaborators", params={"limit": "200"}).mock(
            return_value=Response(
                200,
                json={
                    "results": [{"id": "11", "name": "Asha", "email": "asha@example.com"}],
                    "next_cursor": "n2",
                },
            )
        )
        people = await src.list_people(project_external_id="p1")
    assert [(p.person_id, p.display_name, p.detail) for p in people] == [
        ("11", "Asha", "asha@example.com"),
        ("12", "Mira", None),
    ]


def test_unshared_projects_say_why_nobody_is_listed() -> None:
    assert TodoistSource.people_unavailable_note == "Only shared Todoist projects can assign."


async def test_comment_mention_notifies_and_reads_as_name(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _probe(mock)
        route = mock.post("/api/v1/comments").mock(
            return_value=Response(
                200,
                json={"id": "c1", "posted_uid": "u1", "content": "x", "posted_at": "2026-12-09"},
            )
        )
        await src.add_comment(
            external_id="t1",
            external_url=None,
            body="cc @[Asha](person:11) and @[Asha](person:11) `@[b](person:99)`",
        )
    sent = json.loads(route.calls.last.request.content)
    assert sent["content"] == "cc @Asha and @Asha `@[b](person:99)`"
    assert sent["uids_to_notify"] == [11]


async def test_comment_without_mention_sends_no_notify_list(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _probe(mock)
        route = mock.post("/api/v1/comments").mock(
            return_value=Response(
                200,
                json={"id": "c1", "posted_uid": "u1", "content": "x", "posted_at": "2026-12-09"},
            )
        )
        await src.add_comment(external_id="t1", external_url=None, body="plain")
    assert "uids_to_notify" not in json.loads(route.calls.last.request.content)


async def test_list_people_stops_when_a_page_repeats(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _probe(mock)
        mock.get("/api/v1/projects/p1/collaborators").mock(
            return_value=Response(200, json={"results": [{"id": "1"}], "next_cursor": "same"})
        )
        with pytest.raises(AdapterError):
            await src.list_people(project_external_id="p1")


async def test_a_synced_assignee_is_kept_in_the_payload_by_name(cache: UnifiedCache) -> None:
    # Our own assign write puts the assignee in the payload; the next sync must keep it there.
    src = _make_source(cache)
    answer = {
        "sync_token": "t1",
        "full_sync": True,
        "items": [{"id": "t9", "content": "Ship", "responsible_uid": "11"}],
        "projects": [],
        "user": {"id": "user-1", "full_name": "Me"},
        "collaborators": [{"id": "11", "full_name": "Asha"}],
    }
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=answer))
        result = await src.sync(since=None, identity="user-1")
    assert result.outcome == "ok", result.error
    row = await cache.get_item_by_external(source="todoist", external_id="t9")
    assert row is not None
    assert json.loads(row["raw_payload"])["assignee"] == {"displayName": "Asha", "uniqueName": "11"}
