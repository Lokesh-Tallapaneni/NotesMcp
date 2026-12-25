"""Write-through tests for new notion remote ops."""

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
from notesmcp.sources.notion.source import NotionSource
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


def _ok_db_probe(mock: respx.MockRouter) -> None:
    mock.get("/v1/databases/db-123").mock(
        return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
    )


@pytest.mark.asyncio
async def test_add_comment_posts_with_page_parent(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        route = mock.post("/v1/comments").mock(return_value=Response(200, json={"id": "c1"}))
        await src.add_comment(external_id=_PAGE_ID, external_url=None, body="hi")
    body = json.loads(route.calls.last.request.content)
    assert body["parent"]["page_id"] == _PAGE_ID
    assert body["rich_text"][0]["text"]["content"] == "hi"


@pytest.mark.asyncio
async def test_add_comment_empty_rejected(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.add_comment(external_id=_PAGE_ID, external_url=None, body="")


@pytest.mark.asyncio
async def test_set_assignee_sets_people_property(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        mock.get(f"/v1/pages/{_PAGE_ID}").mock(
            return_value=Response(200, json={"properties": {"Assignee": {"people": []}}})
        )
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_assignee(external_id=_PAGE_ID, external_url=None, assignee="user-uuid")
    body = json.loads(route.calls.last.request.content)
    assert body["properties"]["Assignee"]["people"] == [{"object": "user", "id": "user-uuid"}]


@pytest.mark.asyncio
async def test_set_assignee_none_clears(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_assignee(external_id=_PAGE_ID, external_url=None, assignee=None)
    body = json.loads(route.calls.last.request.content)
    assert body["properties"]["Assignee"]["people"] == []


@pytest.mark.asyncio
async def test_set_remote_status_tries_status_first(cache: UnifiedCache) -> None:
    """Newer DBs use the `status` property type; we try that first."""
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_remote_status(external_id=_PAGE_ID, external_url=None, status="In progress")
    body = json.loads(route.calls.last.request.content)
    assert body["properties"]["Status"]["status"] == {"name": "In progress"}


@pytest.mark.parametrize("kind", ["status", "select"])
async def test_set_remote_status_writes_the_shape_the_property_has(
    cache: UnifiedCache, kind: str
) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(
                200, json={"properties": {"Name": {"type": "title"}, "Stage": {"type": kind}}}
            )
        )
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_remote_status(external_id=_PAGE_ID, external_url=None, status="Done")
    assert route.call_count == 1
    assert json.loads(route.calls.last.request.content) == {
        "properties": {"Stage": {kind: {"name": "Done"}}}
    }


async def test_a_bad_status_option_fails_once_with_notions_message(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(
            return_value=Response(
                400, json={"code": "validation_error", "message": "Invalid status option."}
            )
        )
        with pytest.raises(ValidationError, match="Invalid status option"):
            await src.set_remote_status(external_id=_PAGE_ID, external_url=None, status="Dnoe")
    assert route.call_count == 1


@pytest.mark.asyncio
async def test_set_remote_status_401_does_not_fallback(cache: UnifiedCache) -> None:
    """Non-400 statuses (auth, server, not-found) must propagate without
    masking by the select fallback — operator needs to see the real cause."""
    src = _make_source(cache)
    calls: list[dict] = []

    def _handler(request):
        calls.append(json.loads(request.content))
        return Response(401, json={"message": "API token invalid"})

    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        mock.patch(f"/v1/pages/{_PAGE_ID}").mock(side_effect=_handler)
        with pytest.raises(AdapterError):
            await src.set_remote_status(external_id=_PAGE_ID, external_url=None, status="Done")
    # We must see exactly one (status-shaped) attempt, plus the canonical
    # re-issue through _patch_page — the select fallback must NOT fire.
    assert all("status" in c["properties"]["Status"] for c in calls), calls
    assert not any("select" in c["properties"]["Status"] for c in calls), calls


@pytest.mark.asyncio
async def test_set_remote_status_empty_rejected(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.set_remote_status(external_id=_PAGE_ID, external_url=None, status="   ")


@pytest.mark.asyncio
async def test_add_remote_label_merges_multi_select(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        mock.get(f"/v1/pages/{_PAGE_ID}").mock(
            return_value=Response(
                200,
                json={"properties": {"Tags": {"multi_select": [{"name": "alpha"}]}}},
            )
        )
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.add_remote_label(external_id=_PAGE_ID, external_url=None, label="beta")
    body = json.loads(route.calls.last.request.content)
    names = [o["name"] for o in body["properties"]["Tags"]["multi_select"]]
    assert names == ["alpha", "beta"]


@pytest.mark.asyncio
async def test_add_remote_label_existing_skips_patch(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        mock.get(f"/v1/pages/{_PAGE_ID}").mock(
            return_value=Response(
                200,
                json={"properties": {"Tags": {"multi_select": [{"name": "alpha"}]}}},
            )
        )
        patch_route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.add_remote_label(external_id=_PAGE_ID, external_url=None, label="alpha")
    assert not patch_route.called


@pytest.mark.asyncio
async def test_remove_remote_label_drops(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        mock.get(f"/v1/pages/{_PAGE_ID}").mock(
            return_value=Response(
                200,
                json={
                    "properties": {"Tags": {"multi_select": [{"name": "alpha"}, {"name": "beta"}]}}
                },
            )
        )
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.remove_remote_label(external_id=_PAGE_ID, external_url=None, label="alpha")
    body = json.loads(route.calls.last.request.content)
    names = [o["name"] for o in body["properties"]["Tags"]["multi_select"]]
    assert names == ["beta"]


@pytest.mark.asyncio
async def test_remove_remote_label_absent_is_noop(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        mock.get(f"/v1/pages/{_PAGE_ID}").mock(
            return_value=Response(200, json={"properties": {"Tags": {"multi_select": []}}})
        )
        patch_route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.remove_remote_label(external_id=_PAGE_ID, external_url=None, label="alpha")
    assert not patch_route.called


@pytest.mark.asyncio
async def test_comment_500_raises(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        mock.post("/v1/comments").mock(return_value=Response(500))
        with pytest.raises(AdapterError):
            await src.add_comment(external_id=_PAGE_ID, external_url=None, body="hi")


async def test_a_long_comment_is_split_into_notions_2000_character_pieces(
    cache: UnifiedCache,
) -> None:
    src = _make_source(cache)
    text = "a" * 2000 + "b" * 2000 + "c"
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        route = mock.post("/v1/comments").mock(
            return_value=Response(
                200,
                json={
                    "created_by": {"id": "u1"},
                    "rich_text": [{"plain_text": text}],
                    "created_time": "2026-03-01T10:00:00Z",
                },
            )
        )
        posted = await src.add_comment(external_id=_PAGE_ID, external_url=None, body=text)
    assert posted == Comment(author="u1", body=text, created_at="2026-03-01T10:00:00Z")
    pieces = [
        r["text"]["content"] for r in json.loads(route.calls.last.request.content)["rich_text"]
    ]
    assert pieces == ["a" * 2000, "b" * 2000, "c"]


def _notion_comments(first: int, count: int) -> list[dict[str, object]]:
    return [
        {
            "created_by": {"name": "Ana"},
            "rich_text": [{"plain_text": f"c{n}"}],
            "created_time": "2026-01-01T00:00:00Z",
        }
        for n in range(first, first + count)
    ]


async def test_list_comments_pages_the_thread_and_keeps_the_newest(cache: UnifiedCache) -> None:
    pages = [
        Response(
            200, json={"results": _notion_comments(0, 100), "has_more": True, "next_cursor": "k2"}
        ),
        Response(
            200, json={"results": _notion_comments(100, 20), "has_more": False, "next_cursor": None}
        ),
    ]
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        route = mock.get("/v1/comments").mock(side_effect=pages)
        found = await _make_source(cache).list_comments(
            external_id=_PAGE_ID, external_url=None, limit=30
        )
    assert [c.body for c in found] == [f"c{n}" for n in range(90, 120)]
    assert route.calls[1].request.url.params["start_cursor"] == "k2"
