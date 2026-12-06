"""Notion behaviours the legacy adapter tests asserted, pinned on NotionSource + UnifiedCache."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from typing import Any

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.providers.contract import SyncResult
from notesmcp.sources.notion.source import NotionSource
from tests.providers._context import source_context
from tests.sources.test_notion_source import _PAGE

_API = "https://api.notion.com"
_DB = "/v1/databases/db-123"
_QUERY = "/v1/databases/db-123/query"
_SCHEMA: dict[str, Any] = {
    "Name": {"type": "title"},
    "Body": {"type": "rich_text"},
    "Done": {"type": "checkbox"},
    "Tags": {"type": "multi_select"},
}


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache) -> NotionSource:
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    return NotionSource(source_context(cache, "notion", settings))


def _page(page_id: str = "page-a", edited: str = "2026-06-02T00:00:00.000Z", **props: Any) -> Any:
    page = copy.deepcopy(_PAGE)
    page["id"] = page_id
    page["last_edited_time"] = edited
    page["properties"] = {**page["properties"], **props}  # type: ignore[dict-item]
    return page


def _listing(pages: list[Any]) -> Response:
    return Response(200, json={"results": pages, "has_more": False})


async def _sync(
    src: NotionSource,
    query: Response,
    *,
    schema: dict[str, Any] | None = None,
    since: datetime | None = None,
) -> tuple[SyncResult, list[dict[str, Any]]]:
    """Run one sync; returns the result and the JSON bodies of every database query."""
    bodies: list[dict[str, Any]] = []

    def answer(request: Any) -> Response:
        bodies.append(json.loads(request.content))
        return query

    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        mock.get(_DB).mock(return_value=Response(200, json={"properties": schema or _SCHEMA}))
        mock.post(_QUERY).mock(side_effect=answer)
        result = await src.sync(since=since, identity=None)
    return result, bodies


async def _only_row(cache: UnifiedCache) -> dict[str, Any]:
    rows = await cache.find_item_rows(source="notion", include_archived=True)
    assert len(rows) == 1
    return dict(rows[0])


@pytest.mark.asyncio
async def test_a_query_with_more_results_but_no_cursor_fails_and_removes_nothing(
    cache: UnifiedCache,
) -> None:
    src = _source(cache)
    await _sync(src, _listing([_page("page-a")]))
    truncated = Response(
        200, json={"results": [_page("page-b")], "has_more": True, "next_cursor": None}
    )
    result, _ = await _sync(src, truncated)
    assert result.outcome == "failed"
    assert "has_more=true but next_cursor=null" in (result.error or "")
    assert await cache.get_item_by_external(source="notion", external_id="page-a") is not None


@pytest.mark.asyncio
async def test_a_complete_sync_resumes_from_the_newest_stored_edit(cache: UnifiedCache) -> None:
    src = _source(cache)
    pages = [
        _page("page-a", "2026-06-02T00:00:00.000Z"),
        _page("page-b", "2026-06-03T00:00:00.000Z"),
    ]
    await _sync(src, _listing(pages))
    _, bodies = await _sync(src, _listing(pages))
    assert bodies[0]["filter"] == {
        "timestamp": "last_edited_time",
        "last_edited_time": {"on_or_after": "2026-06-03T00:00:00.000Z"},
    }


@pytest.mark.asyncio
async def test_an_explicit_since_filters_the_query_and_leaves_the_checkpoint(
    cache: UnifiedCache,
) -> None:
    since = datetime(2026, 6, 1, tzinfo=UTC)
    _, bodies = await _sync(_source(cache), _listing([_page()]), since=since)
    assert bodies[0]["filter"]["last_edited_time"] == {"on_or_after": since.isoformat()}
    assert await cache.get_sync_checkpoint("notion:db-123") is None


@pytest.mark.asyncio
async def test_a_custom_title_property_is_read_as_the_title(cache: UnifiedCache) -> None:
    schema = {"Task": {"type": "title"}, "Done": {"type": "checkbox"}}
    page = _page(Task={"type": "title", "title": [{"plain_text": "Custom"}]})
    del page["properties"]["Name"]
    await _sync(_source(cache), _listing([page]), schema=schema)
    assert (await _only_row(cache))["title"] == "Custom"


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ([{"plain_text": "Hello "}, {"plain_text": "world"}], "Hello world"),
        ([], ""),
    ],
)
@pytest.mark.asyncio
async def test_body_is_the_concatenated_rich_text(
    cache: UnifiedCache, runs: list[dict[str, str]], expected: str
) -> None:
    page = _page(Body={"type": "rich_text", "rich_text": runs})
    await _sync(_source(cache), _listing([page]))
    assert (await _only_row(cache))["body"] == expected


@pytest.mark.asyncio
async def test_an_archived_page_is_stored_archived(cache: UnifiedCache) -> None:
    page = _page()
    page["archived"] = True
    await _sync(_source(cache), _listing([page]))
    assert (await _only_row(cache))["archived"] == 1


@pytest.mark.asyncio
async def test_a_project_select_value_does_not_create_a_project(cache: UnifiedCache) -> None:
    schema = {**_SCHEMA, "Project": {"type": "select"}}
    page = _page(Project={"type": "select", "select": {"name": "Work"}})
    await _sync(_source(cache), _listing([page]), schema=schema)
    projects = await cache.list_project_rows(source="notion")
    assert [p["external_id"] for p in projects] == ["db-123"]
    assert (await _only_row(cache))["project_id"] == projects[0]["id"]


@pytest.mark.asyncio
async def test_a_relation_typed_project_property_does_not_stop_the_sync(
    cache: UnifiedCache,
) -> None:
    schema = {**_SCHEMA, "Project": {"type": "relation"}}
    page = _page(Project={"type": "relation", "relation": [{"id": "other-page"}]})
    result, _ = await _sync(_source(cache), _listing([page]), schema=schema)
    assert result.outcome == "ok"
    assert (await _only_row(cache))["external_id"] == "page-a"


@pytest.mark.asyncio
async def test_a_select_typed_tags_property_syncs_without_tags(cache: UnifiedCache) -> None:
    schema = {**_SCHEMA, "Tags": {"type": "select"}}
    page = _page(Tags={"type": "select", "select": {"name": "bug"}})
    result, _ = await _sync(_source(cache), _listing([page]), schema=schema)
    assert result.outcome == "ok"
    row = await _only_row(cache)
    assert list(await cache.get_item_tag_ids(str(row["id"]))) == []


@pytest.mark.asyncio
async def test_backend_info_names_the_database_and_never_the_token(cache: UnifiedCache) -> None:
    info = await _source(cache).backend_info()
    assert info == {"backend": "notion", "identity": {"database_id": "db-123"}, "is_remote": True}
    assert "secret_" not in json.dumps(info)


@pytest.mark.asyncio
async def test_sync_status_before_any_sync_is_empty_and_calls_nothing(cache: UnifiedCache) -> None:
    with respx.mock(base_url=_API) as mock:
        status = await _source(cache).sync_status()
    assert not mock.calls
    assert status.name == "notion"
    assert status.items_cached == 0
    assert status.last_sync_at is None


async def test_the_checkpoint_belongs_to_the_database_it_was_read_from(cache: UnifiedCache) -> None:
    await cache.set_sync_checkpoint("notion:db-OTHER", "2026-12-01T00:00:00.000Z")
    _, bodies = await _sync(_source(cache), _listing([_page()]))
    assert "filter" not in bodies[0] or bodies[0]["filter"] is None
    assert await cache.get_sync_checkpoint("notion:db-123") == "2026-06-02T00:00:00.000Z"
    await cache.clear_sync_checkpoints("notion")
    assert await cache.get_sync_checkpoint("notion:db-123") is None
    assert await cache.get_sync_checkpoint("notion:db-OTHER") is None
