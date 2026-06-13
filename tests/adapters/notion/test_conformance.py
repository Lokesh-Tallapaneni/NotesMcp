"""NotionAdapter conformance against the shared StorageAdapter contract."""

from __future__ import annotations

import itertools
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest_asyncio
import respx

from notesmcp.adapters.notion import NotionAdapter
from tests.adapters._conformance import ConformanceTests

_BASE = "https://api.notion.com"

_SCHEMA = {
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


def _install(mock: respx.MockRouter) -> None:
    page_ids = itertools.count(1)
    pages: dict[str, dict] = {}

    mock.get("/v1/databases/db123", name="schema").mock(
        return_value=httpx.Response(200, json=_SCHEMA)
    )
    mock.post("/v1/databases/db123/query", name="query").mock(
        return_value=httpx.Response(200, json={"results": [], "has_more": False})
    )

    def create_page(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        pid = f"page-{next(page_ids)}"
        page = {
            "id": pid,
            "archived": False,
            "created_time": "2026-05-17T12:00:00.000Z",
            "last_edited_time": "2026-05-17T12:00:00.000Z",
            "properties": body.get("properties", {}),
        }
        pages[pid] = page
        return httpx.Response(200, json=page)

    def patch_page(request: httpx.Request) -> httpx.Response:
        pid = request.url.path.rstrip("/").rsplit("/", 1)[-1]
        body = json.loads(request.content)
        page = pages.setdefault(
            pid,
            {
                "id": pid,
                "archived": False,
                "created_time": "2026-05-17T12:00:00.000Z",
                "last_edited_time": "2026-05-17T12:00:00.000Z",
                "properties": {},
            },
        )
        if "properties" in body:
            page["properties"] = body["properties"]
        if "archived" in body:
            page["archived"] = body["archived"]
        return httpx.Response(200, json=page)

    mock.post("/v1/pages", name="create_page").mock(side_effect=create_page)
    mock.patch(url__regex=r".*/v1/pages/[^/?]+", name="patch_page").mock(side_effect=patch_page)


class TestNotionConformance(ConformanceTests):
    @pytest_asyncio.fixture
    async def adapter(self, tmp_path: Path) -> AsyncIterator[NotionAdapter]:
        with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
            _install(mock)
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
