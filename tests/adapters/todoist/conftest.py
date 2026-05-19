"""Shared fixtures for Todoist adapter tests.

Provides:
- `respx_mock`: yields a configured `respx.MockRouter` with the auth probe
  already mocked. Tests can register more routes on it.
- `adapter`: a ready-to-use `TodoistAdapter` opened against a temp cache path.
  Closed automatically on teardown.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import respx

from notesmcp.adapters.todoist import TodoistAdapter

_PROBE_RESPONSE = {
    "sync_token": "abc",
    "full_sync": True,
    "items": [],
    "projects": [],
    "labels": [],
    "sections": [],
    "temp_id_mapping": {},
    "sync_status": {},
}


@pytest.fixture
def respx_mock() -> respx.MockRouter:
    """A respx mock with the auth probe pre-registered.

    Used as a normal context manager OR plain fixture: the test owns enter/exit.
    """
    return respx.mock(base_url="https://api.todoist.com", assert_all_called=False)


@pytest_asyncio.fixture
async def adapter(
    tmp_path: Path, respx_mock: respx.MockRouter
) -> AsyncIterator[TodoistAdapter]:
    """A `TodoistAdapter` opened against a temp cache and a respx-mocked API."""
    respx_mock.post("/sync/v9/sync", name="probe").mock(
        return_value=httpx.Response(200, json=_PROBE_RESPONSE)
    )
    with respx_mock:
        ad = TodoistAdapter(token="t1", cache_path=tmp_path / "td.db")
        await ad.open()
        try:
            yield ad
        finally:
            await ad.close()
