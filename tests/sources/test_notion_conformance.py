"""NotionSource against the shared source contract (port of the legacy Notion conformance)."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.notion.source import NotionSource
from tests.providers._context import source_context
from tests.sources._conformance import SourceConformance
from tests.sources.test_notion_source import _PAGE

_API = "https://api.notion.com"
_SCHEMA = {"properties": {"Name": {"type": "title"}, "Done": {"type": "checkbox"}}}


def _page(page_id: str) -> dict[str, Any]:
    page = copy.deepcopy(_PAGE)
    page["id"] = page_id
    return page


class TestNotionConformance(SourceConformance):
    source_name = "notion"
    expected_external_ids = frozenset({"page-a", "page-b"})

    def make_source(self, cache: UnifiedCache) -> NotionSource:
        settings = Settings()
        settings.notion_token = SecretStr("secret_test")
        settings.notion_database_id = "db-123"
        return NotionSource(source_context(cache, "notion", settings))

    @contextmanager
    def _mock(self, query: Response) -> Iterator[respx.MockRouter]:
        with respx.mock(base_url=_API, assert_all_called=False) as mock:
            mock.get("/v1/databases/db-123").mock(return_value=Response(200, json=_SCHEMA))
            mock.post("/v1/databases/db-123/query").mock(return_value=query)
            yield mock

    def upstream(self) -> Any:
        pages = [_page(i) for i in sorted(self.expected_external_ids)]
        return self._mock(Response(200, json={"results": pages, "has_more": False}))

    def failing_upstream(self) -> Any:
        return self._mock(Response(500, json={"message": "boom"}))
