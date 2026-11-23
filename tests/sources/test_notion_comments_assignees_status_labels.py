"""Write-through tests for new notion remote ops."""

from __future__ import annotations

import json

import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, ValidationError
from notesmcp.sources.notion import NotionSource

_PAGE_ID = "1a2b3c-page"


@pytest.fixture
async def cache(tmp_path):
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> NotionSource:
    s = Settings()
    s.notion_token = "secret_test"
    s.notion_database_id = "db-123"
    return NotionSource(cache=cache, settings=s)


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


@pytest.mark.asyncio
async def test_set_remote_status_falls_back_to_select_on_400(cache: UnifiedCache) -> None:
    """If the property is `select` not `status`, the first PATCH 400s; try again."""
    src = _make_source(cache)
    calls: list[dict] = []

    def _handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if "status" in body["properties"]["Status"]:
            return Response(400, json={"message": "wrong type"})
        return Response(200, json={})

    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        _ok_db_probe(mock)
        mock.patch(f"/v1/pages/{_PAGE_ID}").mock(side_effect=_handler)
        await src.set_remote_status(external_id=_PAGE_ID, external_url=None, status="Done")
    assert len(calls) == 2
    assert "status" in calls[0]["properties"]["Status"]
    assert "select" in calls[1]["properties"]["Status"]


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
