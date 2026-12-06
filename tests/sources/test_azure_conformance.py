"""AzureSource against the shared source contract (ported from the legacy adapter conformance)."""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Any

import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.providers.testing import SourceConformance
from notesmcp.sources.azure.source import AzureSource
from tests.providers._context import source_context
from tests.sources.test_azure_source import _WORK_ITEM, _install_probe_mocks

_WIQL = "/orgX/projectY/_apis/wit/wiql"
_ITEMS = "/orgX/projectY/_apis/wit/workitems"
_LISTED = [_WORK_ITEM, {**_WORK_ITEM, "id": 43}]


class TestAzureConformance(SourceConformance):
    source_name = "azure"
    identity = "user@example.com"
    expected_external_ids = frozenset({"42", "43"})

    def make_source(self, cache: UnifiedCache) -> Any:
        settings = Settings()
        settings.azure_org = "orgX"
        settings.azure_project = "projectY"
        settings.azure_token = SecretStr("pat_test")
        return AzureSource(source_context(cache, "azure", settings))

    def _router(self) -> respx.MockRouter:
        mock = respx.mock(base_url="https://dev.azure.com", assert_all_called=False)
        _install_probe_mocks(mock)
        return mock

    def upstream(self) -> AbstractContextManager[Any]:
        mock = self._router()
        mock.post(_WIQL).mock(
            return_value=Response(
                200,
                json={
                    "asOf": "2099-01-01T00:00:00Z",
                    "workItems": [{"id": w["id"]} for w in _LISTED],
                },
            )
        )
        mock.get(_ITEMS).mock(return_value=Response(200, json={"value": _LISTED}))
        return mock

    def failing_upstream(self) -> AbstractContextManager[Any]:
        mock = self._router()
        mock.post(_WIQL).mock(return_value=Response(500, json={"message": "boom"}))
        return mock
