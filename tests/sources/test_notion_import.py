"""Importing one Notion page by id: the id's form, the page's database and the returned id."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.sources.notion.source import NotionSource
from tests.databases import make_cache
from tests.providers._context import source_context

_DB = "0b1c2d3e-4f50-6172-8394-a5b6c7d8e9f0"
_PAGE_ID = "11112222-3333-4444-5555-666677778888"


def _page(parent: dict[str, str]) -> dict[str, object]:
    return {
        "object": "page",
        "id": _PAGE_ID,
        "url": "https://www.notion.so/Hello-1111222233334444555566667777888",
        "parent": parent,
        "created_time": "2026-06-01T00:00:00.000Z",
        "last_edited_time": "2026-06-02T00:00:00.000Z",
        "archived": False,
        "properties": {"Name": {"type": "title", "title": [{"plain_text": "Hello"}]}},
    }


@pytest.fixture
async def cache(tmp_path) -> AsyncIterator[UnifiedCache]:  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache) -> NotionSource:
    return NotionSource(
        source_context(
            cache, "notion", Settings(notion_token="secret_test", notion_database_id=_DB)
        )
    )


async def _import(cache: UnifiedCache, external_id: str, page: dict[str, object]) -> str:
    src = _source(cache)
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get(f"/v1/databases/{_DB}").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        mock.get(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json=page))
        return await src.import_remote(external_id)


@pytest.mark.parametrize("given", [_PAGE_ID, _PAGE_ID.replace("-", ""), _PAGE_ID.upper()])
async def test_a_page_id_with_or_without_dashes_imports_the_page(
    cache: UnifiedCache, given: str
) -> None:
    item_id = await _import(cache, given, _page({"type": "database_id", "database_id": _DB}))
    row = await cache.get_item_by_external(source="notion", external_id=_PAGE_ID)
    assert row is not None and str(row["id"]) == item_id


async def test_a_page_of_another_database_or_page_is_refused_before_anything_is_stored(
    cache: UnifiedCache,
) -> None:
    with pytest.raises(ValidationError, match="not in the Notion database"):
        await _import(cache, _PAGE_ID, _page({"type": "page_id", "page_id": _DB}))
    assert await cache.count_items(source="notion") == 0


async def test_text_that_is_not_a_page_id_is_refused(cache: UnifiedCache) -> None:
    with pytest.raises(ValidationError, match="page id"):
        await _source(cache).import_remote("not-a-page")
