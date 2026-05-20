"""Tool-level tests for notion_sync and notion_sync_status."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import respx

from notesmcp.adapters.notion import NotionAdapter
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import ToolError, Tools, build_tools
from tests.core.fake_adapter import FakeAdapter

pytestmark = pytest.mark.asyncio

_BASE = "https://api.notion.com"

_SCHEMA_BODY = {
    "id": "db123",
    "properties": {
        "Name": {"id": "title", "type": "title", "title": {}},
        "Body": {"id": "b", "type": "rich_text", "rich_text": {}},
        "Done": {"id": "d", "type": "checkbox", "checkbox": {}},
        "Tags": {"id": "t", "type": "multi_select", "multi_select": {"options": []}},
        "Project": {"id": "p", "type": "select", "select": {"options": []}},
        "Due": {"id": "u", "type": "date", "date": {}},
    },
}


def _clock() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def nt_tools(tmp_path: Path) -> AsyncIterator[Tools]:
    """Tools wired to a real NotionAdapter against a respx-mocked Notion API."""
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get("/v1/databases/db123", name="schema").mock(
            return_value=httpx.Response(200, json=_SCHEMA_BODY)
        )
        mock.post("/v1/databases/db123/query", name="query").mock(
            return_value=httpx.Response(200, json={"results": [], "has_more": False})
        )
        adapter = NotionAdapter(
            token="t",
            database_id="db123",
            cache_path=tmp_path / "nt.db",
        )
        await adapter.open()
        try:
            yield build_tools(ItemService(adapter=adapter, clock=_clock))
        finally:
            await adapter.close()


@pytest_asyncio.fixture
async def fake_tools() -> Tools:
    """Tools wired to a non-Notion adapter (FakeAdapter)."""
    return build_tools(ItemService(adapter=FakeAdapter(), clock=_clock))


async def test_notion_sync_dispatches(nt_tools: Tools) -> None:
    result = await nt_tools.notion_sync()
    assert result["ok"] is True
    assert isinstance(result["duration_ms"], int)


async def test_notion_sync_status_snapshot(nt_tools: Tools) -> None:
    status = await nt_tools.notion_sync_status()
    assert status["backend"] == "notion"
    assert status["items_cached"] == 0
    assert "last_sync_at" in status


async def test_notion_sync_rejects_non_notion_backend(fake_tools: Tools) -> None:
    with pytest.raises(ToolError) as ei:
        await fake_tools.notion_sync()
    assert ei.value.code == "adapter_error"
    assert "notion" in str(ei.value).lower()


async def test_notion_sync_status_rejects_non_notion_backend(
    fake_tools: Tools,
) -> None:
    with pytest.raises(ToolError) as ei:
        await fake_tools.notion_sync_status()
    assert ei.value.code == "adapter_error"
