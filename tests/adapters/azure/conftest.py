"""Shared fixtures for Azure DevOps adapter tests.

Provides:
- `respx_mock`: yields a configured `respx.MockRouter` with auth probe pre-registered.
- `adapter`: a ready-to-use `AzureDevOpsAdapter` opened against a temp cache path.
  Closed automatically on teardown.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter

_STATES_BODY = {
    "count": 3,
    "value": [
        {"name": "To Do", "category": "Proposed"},
        {"name": "Doing", "category": "InProgress"},
        {"name": "Done", "category": "Completed"},
    ],
}


@pytest.fixture
def respx_mock() -> respx.MockRouter:
    """A respx mock with auth probe and states endpoint pre-registered."""
    return respx.mock(
        base_url="https://dev.azure.com/myorg/myproj/_apis",
        assert_all_called=False,
    )


@pytest_asyncio.fixture
async def adapter(
    tmp_path: Path, respx_mock: respx.MockRouter
) -> AsyncIterator[AzureDevOpsAdapter]:
    """An `AzureDevOpsAdapter` opened against a temp cache and a respx-mocked API."""
    respx_mock.get("/wit/fields", name="probe").mock(
        return_value=httpx.Response(200, json={"value": []})
    )
    respx_mock.get("/wit/workitemtypes/Task/states", name="states").mock(
        return_value=httpx.Response(200, json=_STATES_BODY)
    )
    with respx_mock:
        ad = AzureDevOpsAdapter(
            org="myorg",
            project="myproj",
            token="pat",
            cache_path=tmp_path / "az.db",
        )
        await ad.open()
        try:
            yield ad
        finally:
            await ad.close()
