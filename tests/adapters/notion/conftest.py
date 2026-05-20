"""Shared fixtures for Notion adapter tests.

Provides:
- `respx_mock`: yields a configured `respx.MockRouter` for api.notion.com.
- `adapter`: a ready-to-use `NotionAdapter` opened against a temp cache path.
  Closed automatically on teardown.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import respx

from notesmcp.adapters.notion import NotionAdapter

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


@pytest.fixture
def respx_mock() -> respx.MockRouter:
    """A respx mock router for the Notion API base URL."""
    return respx.mock(base_url="https://api.notion.com", assert_all_called=False)


@pytest_asyncio.fixture
async def adapter(
    tmp_path: Path, respx_mock: respx.MockRouter
) -> AsyncIterator[NotionAdapter]:
    """A `NotionAdapter` opened against a temp cache and a respx-mocked API."""
    # Both the auth probe in _NotionClient.open and _ensure_schema call GET /v1/databases/db123.
    respx_mock.get("/v1/databases/db123", name="schema").mock(
        return_value=httpx.Response(200, json=_SCHEMA_BODY)
    )
    with respx_mock:
        ad = NotionAdapter(
            token="t",
            database_id="db123",
            cache_path=tmp_path / "nt.db",
        )
        await ad.open()
        try:
            yield ad
        finally:
            await ad.close()
