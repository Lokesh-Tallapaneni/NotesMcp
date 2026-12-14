"""Notion lists workspace people, writes @mentions as user mentions and reads them back."""

from __future__ import annotations

import json

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.sources.notion.source import NotionSource, _plain_rich_text, _rich_text
from tests.databases import make_cache
from tests.providers._context import source_context

_PAGE_ID = "1a2b3c-page"


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> NotionSource:
    s = Settings()
    s.notion_token = SecretStr("secret_test")
    s.notion_database_id = "db-123"
    return NotionSource(source_context(cache, "notion", s))


def _probe(mock: respx.MockRouter) -> None:
    mock.get("/v1/databases/db-123").mock(
        return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
    )


def _user(uid: str, name: str, email: str | None = None, kind: str = "person") -> dict:
    user: dict = {"object": "user", "id": uid, "name": name, "type": kind}
    if kind == "person":
        user["person"] = {"email": email} if email else {}
    return user


async def test_list_people_reads_paginated_users(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _probe(mock)
        mock.get("/v1/users", params={"page_size": "100", "start_cursor": "c2"}).mock(
            return_value=Response(200, json={"results": [_user("u2", "Mira")], "has_more": False})
        )
        mock.get("/v1/users", params={"page_size": "100"}).mock(
            return_value=Response(
                200,
                json={
                    "results": [
                        _user("u1", "Asha", "asha@example.com"),
                        _user("b1", "Bot", kind="bot"),
                    ],
                    "has_more": True,
                    "next_cursor": "c2",
                },
            )
        )
        people = await src.list_people(project_external_id="db-123")
    assert [(p.person_id, p.display_name, p.detail) for p in people] == [
        ("u1", "Asha", "asha@example.com"),
        ("u2", "Mira", None),
    ]
    assert not any("Read user information" in w for w in src.status_warnings())


async def test_list_people_403_warns_and_returns_empty(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _probe(mock)
        mock.get("/v1/users", params={"page_size": "100"}).mock(
            return_value=Response(403, json={"code": "restricted_resource"})
        )
        assert await src.list_people(project_external_id="db-123") == []
    assert any("Read user information" in w for w in src.status_warnings())


def test_rich_text_writes_user_mention_run() -> None:
    runs = _rich_text("ping @[Asha](person:u1) now")
    assert runs == [
        {"type": "text", "text": {"content": "ping "}},
        {"type": "mention", "mention": {"type": "user", "user": {"id": "u1"}}},
        {"type": "text", "text": {"content": " now"}},
    ]


def test_user_mention_run_reads_as_token() -> None:
    prop = {
        "rich_text": [
            {"type": "text", "plain_text": "ping "},
            {
                "type": "mention",
                "plain_text": "@Asha",
                "mention": {"type": "user", "user": {"object": "user", "id": "u1"}},
            },
        ]
    }
    assert _plain_rich_text(prop) == "ping @[Asha](person:u1)"


def test_body_with_mention_reads_back_unchanged() -> None:
    body = "ask @[Asha](person:u1) about `@[x](person:y)`"
    echoed = []
    for run in _rich_text(body):
        if run["type"] == "mention":
            echoed.append({**run, "plain_text": "@Asha"})
        else:
            echoed.append({**run, "plain_text": run["text"]["content"]})
    assert _plain_rich_text({"rich_text": echoed}) == body


async def test_comment_sends_user_mention(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _probe(mock)
        route = mock.post("/v1/comments").mock(return_value=Response(200, json={"id": "c1"}))
        await src.add_comment(external_id=_PAGE_ID, external_url=None, body="@[Asha](person:u1) hi")
    sent = json.loads(route.calls.last.request.content)["rich_text"]
    assert sent[0] == {"type": "mention", "mention": {"type": "user", "user": {"id": "u1"}}}


async def test_list_people_stops_when_a_page_repeats(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _probe(mock)
        mock.get("/v1/users").mock(
            return_value=Response(
                200, json={"results": [_user("u1", "Asha")], "has_more": True, "next_cursor": "c"}
            )
        )
        with pytest.raises(AdapterError):
            await src.list_people(project_external_id="db-123")
