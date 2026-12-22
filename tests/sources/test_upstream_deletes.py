"""Azure DevOps and Notion drop cached items their upstream no longer lists; others stay."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.azure import source as azure_module
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.notion.source import NotionSource
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_azure_source import _WORK_ITEM, _install_probe_mocks
from tests.sources.test_notion_source import _PAGE

_WIQL = "/orgX/projectY/_apis/wit/wiql"
_ITEMS = "/orgX/projectY/_apis/wit/workitems"


@pytest.fixture(autouse=True)
def every_azure_sync_lists_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests are about what a full listing removes; between full listings Azure reads its
    recycle bin instead (tests/sources/test_azure_sync_health.py covers that)."""
    monkeypatch.setattr(azure_module, "_FULL_LISTING_EVERY", timedelta(0))


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _external_ids(cache: UnifiedCache, source: str) -> set[str]:
    rows = await cache.find_item_rows(source=source, include_archived=True)
    return {str(r["external_id"]) for r in rows}


# --- Azure DevOps ---------------------------------------------------------------------------


def _work_item(number: int) -> dict[str, object]:
    item = copy.deepcopy(_WORK_ITEM)
    item["id"] = number
    return item


def _azure(cache: UnifiedCache) -> AzureSource:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    return AzureSource(source_context(cache, "azure", settings))


async def _azure_sync(cache: UnifiedCache, listed: list[int]):  # type: ignore[no-untyped-def]
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post(_WIQL).mock(
            return_value=Response(
                200, json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": n} for n in listed]}
            )
        )
        mock.get(_ITEMS).mock(
            return_value=Response(200, json={"value": [_work_item(n) for n in listed]})
        )
        return await _azure(cache).sync(since=None, identity=None)


@pytest.mark.asyncio
async def test_azure_removes_a_work_item_the_project_no_longer_lists(cache: UnifiedCache) -> None:
    await _azure_sync(cache, [42, 43])
    result = await _azure_sync(cache, [43])
    assert result.outcome == "ok"
    assert result.items_deleted == 1
    assert await _external_ids(cache, "azure") == {"43"}


@pytest.mark.asyncio
async def test_azure_keeps_everything_that_is_still_listed(cache: UnifiedCache) -> None:
    await _azure_sync(cache, [42, 43])
    result = await _azure_sync(cache, [42, 43])
    assert result.items_deleted == 0
    assert await _external_ids(cache, "azure") == {"42", "43"}


@pytest.mark.asyncio
async def test_azure_never_removes_on_a_capped_listing(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _azure_sync(cache, [42, 43])
    monkeypatch.setattr(azure_module, "_WIQL_LISTING_CAP", 1)
    result = await _azure_sync(cache, [43])
    assert result.items_deleted == 0
    assert await _external_ids(cache, "azure") == {"42", "43"}


@pytest.mark.asyncio
async def test_azure_keeps_items_when_the_listing_fails(cache: UnifiedCache) -> None:
    await _azure_sync(cache, [42, 43])
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post(_WIQL).mock(return_value=Response(500, json={}))
        result = await _azure(cache).sync(since=None, identity=None)
    assert result.outcome == "failed"
    assert await _external_ids(cache, "azure") == {"42", "43"}


# --- Notion ---------------------------------------------------------------------------------


def _page(page_id: str) -> dict[str, object]:
    page = copy.deepcopy(_PAGE)
    page["id"] = page_id
    return page


_T0 = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _notion(cache: UnifiedCache, now: datetime = _T0) -> NotionSource:
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    return NotionSource(source_context(cache, "notion", settings, clock=lambda: now))


async def _notion_sync(  # type: ignore[no-untyped-def]
    cache: UnifiedCache, live: list[str], status: int = 200, now: datetime = _T0, queries=None
):
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        route = mock.post("/v1/databases/db-123/query").mock(
            return_value=Response(
                status, json={"results": [_page(p) for p in live], "has_more": False}
            )
        )
        result = await _notion(cache, now).sync(since=None, identity=None)
        if queries is not None:
            queries.append(route.call_count)
        return result


@pytest.mark.asyncio
async def test_notion_removes_a_page_the_database_no_longer_lists(cache: UnifiedCache) -> None:
    await _notion_sync(cache, ["page-a", "page-b"])
    result = await _notion_sync(cache, ["page-b"], now=_T0 + timedelta(hours=6))
    assert result.items_deleted == 1
    assert await _external_ids(cache, "notion") == {"page-b"}


@pytest.mark.asyncio
async def test_notion_lists_every_page_at_most_every_six_hours(cache: UnifiedCache) -> None:
    queries: list[int] = []
    await _notion_sync(cache, ["page-a", "page-b"], queries=queries)
    result = await _notion_sync(cache, ["page-b"], now=_T0 + timedelta(hours=1), queries=queries)
    assert queries == [1, 1], "the first run's own listing counts; the next only reads changes"
    assert result.items_deleted == 0


@pytest.mark.asyncio
async def test_notion_keeps_pages_that_are_still_listed(cache: UnifiedCache) -> None:
    await _notion_sync(cache, ["page-a", "page-b"])
    result = await _notion_sync(cache, ["page-a", "page-b"])
    assert result.items_deleted == 0
    assert await _external_ids(cache, "notion") == {"page-a", "page-b"}


@pytest.mark.asyncio
async def test_notion_keeps_pages_when_the_query_fails(cache: UnifiedCache) -> None:
    await _notion_sync(cache, ["page-a"])
    result = await _notion_sync(cache, [], status=500)
    assert result.outcome == "failed"
    assert await _external_ids(cache, "notion") == {"page-a"}


# --- the cache primitive --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_placeholders_and_other_sources_survive_a_pruning_pass(cache: UnifiedCache) -> None:
    await cache.upsert_item(
        id="01LOCAL000000000000000001", source="local", external_id=None, title="mine"
    )
    await cache.upsert_item(
        id="01NOTION00000000000000001", source="notion", external_id="gone", title="x"
    )
    await cache.ensure_placeholder(
        id="01PLACE0000000000000000001",
        source="notion",
        external_id="related",
        title="related",
        external_url=None,
    )
    gone, _ = await cache.remove_items_missing_upstream(source="notion", present_external_ids=set())
    assert gone == ["01NOTION00000000000000001"]
    assert len(await cache.find_item_rows(source="local", include_archived=True)) == 1
    assert await cache.get_item_by_external(source="notion", external_id="related") is not None
    assert await cache.remove_items_missing_upstream(
        source="local", present_external_ids=set()
    ) == (
        [],
        [],
    )


@pytest.mark.asyncio
async def test_a_notion_page_is_stored_whole_or_not_at_all(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.sources.notion import source as notion

    async def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("crash while linking relations")

    monkeypatch.setattr(notion, "apply_relations", fail)
    with pytest.raises(RuntimeError):
        await _notion(cache)._upsert_page(_page("page-a"), None)
    assert await _external_ids(cache, "notion") == set()
