"""A 200 whose body is not JSON is an AdapterError on every source read, never a raw ValueError."""

from __future__ import annotations

from typing import Any

import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.sources.azure.client import AzureClient
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.notion.source import NotionSource
from notesmcp.sources.todoist.source import TodoistSource
from tests.providers._context import source_context

_NOT_JSON = Response(200, text="<html>maintenance</html>")


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _notion(cache: UnifiedCache) -> NotionSource:
    settings = Settings(notion_token="t", notion_database_id="db", notion_user_id="u")
    src = NotionSource(source_context(cache, "notion", settings))
    await src._client.connect()
    src._opened = src._client_open = True
    return src


async def _azure(cache: UnifiedCache) -> AzureSource:
    settings = Settings(azure_org="o", azure_project="p", azure_token="t", azure_upn="me@x")
    src = AzureSource(source_context(cache, "azure", settings))
    await src._client.connect()
    src._client_open = True
    return src


async def _todoist(cache: UnifiedCache) -> TodoistSource:
    settings = Settings(todoist_token="t", todoist_user_id="u")
    src = TodoistSource(source_context(cache, "todoist", settings))
    await src._client.connect()
    src._opened = True
    return src


async def test_notion_tag_read(cache: UnifiedCache) -> None:
    src = await _notion(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get("/v1/pages/p1").mock(return_value=_NOT_JSON)
        with pytest.raises(AdapterError, match="not JSON"):
            await src._read_tags("p1")
        with pytest.raises(AdapterError, match="not JSON"):
            await src._read_people("p1")
    await src.close()


async def test_azure_tag_read(cache: UnifiedCache) -> None:
    src = await _azure(cache)
    src._opened = True
    with respx.mock(base_url="https://dev.azure.com/o/p/_apis") as mock:
        mock.get("/wit/workitems/7").mock(
            return_value=Response(200, text="{oops", headers={"Content-Type": "application/json"})
        )
        with pytest.raises(AdapterError, match="not JSON"):
            await src._read_tags("7")
    await src.close()


async def test_azure_state_discovery_treats_a_bad_body_as_not_answered(
    cache: UnifiedCache,
) -> None:
    src = await _azure(cache)
    with respx.mock(base_url="https://dev.azure.com/o/p/_apis") as mock:
        mock.get("/wit/workitemtypes/Task/states").mock(
            return_value=Response(200, text="{oops", headers={"Content-Type": "application/json"})
        )
        assert await src._load_done_states() is False
    await src.close()


async def test_azure_work_item_batch() -> None:
    client = AzureClient(org="o", project="p", token="t")
    await client.connect()
    with respx.mock(base_url="https://dev.azure.com/o/p/_apis") as mock:
        mock.get("/wit/workitems").mock(
            return_value=Response(200, text="{oops", headers={"Content-Type": "application/json"})
        )
        with pytest.raises(AdapterError, match="not JSON"):
            await client.get_work_items([1])
    await client.close()


async def test_todoist_label_read(cache: UnifiedCache) -> None:
    src = await _todoist(cache)
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.get("/api/v1/tasks/t1").mock(return_value=_NOT_JSON)
        with pytest.raises(AdapterError, match="not JSON"):
            await src._read_task_labels("t1")
    await src.close()
