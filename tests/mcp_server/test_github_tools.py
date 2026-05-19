"""Tool-level tests for github_sync and github_sync_status."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import ToolError, Tools, build_tools
from tests.core.fake_adapter import FakeAdapter

pytestmark = pytest.mark.asyncio


def _clock() -> datetime:
    return datetime(2026, 5, 18, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def gh_tools(tmp_path: Path) -> AsyncIterator[Tools]:
    """Tools wired to a real GitHubAdapter against a respx-mocked GitHub."""
    with respx.mock(
        base_url="https://api.github.com", assert_all_called=False
    ) as mock:
        mock.get("/repos/o/r", name="probe").mock(
            return_value=httpx.Response(
                200, json={}, headers={"X-RateLimit-Remaining": "4999"}
            )
        )
        mock.get(
            "/repos/o/r/labels", params={"per_page": "100"}, name="L"
        ).mock(return_value=httpx.Response(200, json=[]))
        mock.get(
            "/repos/o/r/milestones",
            params={"state": "all", "per_page": "100"},
            name="M",
        ).mock(return_value=httpx.Response(200, json=[]))
        mock.get(
            "/repos/o/r/issues",
            params={"state": "all", "per_page": "100"},
            name="I",
        ).mock(return_value=httpx.Response(200, json=[]))
        adapter = GitHubAdapter(
            token="ghp_test",
            owner="o",
            repo="r",
            cache_path=tmp_path / "gh.db",
        )
        await adapter.open()
        try:
            yield build_tools(ItemService(adapter=adapter, clock=_clock))
        finally:
            await adapter.close()


@pytest_asyncio.fixture
async def fake_tools() -> Tools:
    """Tools wired to a non-GitHub adapter (FakeAdapter)."""
    return build_tools(ItemService(adapter=FakeAdapter(), clock=_clock))


async def test_github_sync_dispatches_to_adapter(gh_tools: Tools) -> None:
    result = await gh_tools.github_sync()
    assert result["ok"] is True
    assert "duration_ms" in result
    assert isinstance(result["duration_ms"], int)


async def test_github_sync_status_returns_diagnostic_snapshot(
    gh_tools: Tools,
) -> None:
    status = await gh_tools.github_sync_status()
    assert status["backend"] == "github"
    assert status["owner"] == "o"
    assert status["repo"] == "r"
    assert status["items_cached"] == 0
    assert status["milestones_cached"] == 0
    assert status["labels_cached"] == 0
    assert "ratelimit_remaining" in status
    assert "last_sync_at" in status


async def test_github_sync_rejects_non_github_backend(
    fake_tools: Tools,
) -> None:
    with pytest.raises(ToolError) as ei:
        await fake_tools.github_sync()
    assert ei.value.code == "adapter_error"
    assert "github" in str(ei.value).lower()


async def test_github_sync_status_rejects_non_github_backend(
    fake_tools: Tools,
) -> None:
    with pytest.raises(ToolError) as ei:
        await fake_tools.github_sync_status()
    assert ei.value.code == "adapter_error"
