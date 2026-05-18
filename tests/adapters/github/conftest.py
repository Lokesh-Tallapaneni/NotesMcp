"""Shared fixtures for GitHub adapter tests.

Provides:
- `respx_mock`: yields a configured `respx.MockRouter` with the auth probe
  already mocked. Tests can register more routes on it.
- `adapter`: a ready-to-use `GitHubAdapter` opened against a temp cache path.
  Closed automatically on teardown.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import respx

from notesmcp.adapters.github import GitHubAdapter


@pytest.fixture
def respx_mock() -> respx.MockRouter:
    """A respx mock with the auth probe pre-registered.

    Used as a normal context manager OR plain fixture: the test owns enter/exit.
    """
    return respx.mock(base_url="https://api.github.com", assert_all_called=False)


@pytest_asyncio.fixture
async def adapter(
    tmp_path: Path, respx_mock: respx.MockRouter
) -> AsyncIterator[GitHubAdapter]:
    """A `GitHubAdapter` opened against a temp cache and a respx-mocked API."""
    respx_mock.get("/repos/o/r", name="probe").mock(
        return_value=httpx.Response(200, json={})
    )
    with respx_mock:
        ad = GitHubAdapter(
            token="ghp_test",
            owner="o",
            repo="r",
            cache_path=tmp_path / "gh.db",
        )
        await ad.open()
        try:
            yield ad
        finally:
            await ad.close()
