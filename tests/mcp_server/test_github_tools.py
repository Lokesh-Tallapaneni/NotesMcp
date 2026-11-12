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
from notesmcp.core.errors import AdapterError
from notesmcp.core.services import ItemService
from notesmcp.web.routes.backends import HANDLERS
from tests.core.fake_adapter import FakeAdapter

github_sync, github_sync_status = HANDLERS["github"]

pytestmark = pytest.mark.asyncio


def _clock() -> datetime:
    return datetime(2026, 5, 18, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def gh_svc(tmp_path: Path) -> AsyncIterator[ItemService]:
    """ItemService wired to a real GitHubAdapter against a respx-mocked GitHub."""
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/repos/o/r", name="probe").mock(
            return_value=httpx.Response(200, json={}, headers={"X-RateLimit-Remaining": "4999"})
        )
        mock.get("/repos/o/r/labels", params={"per_page": "100"}, name="L").mock(
            return_value=httpx.Response(200, json=[])
        )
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
            yield ItemService(adapter=adapter, clock=_clock)
        finally:
            await adapter.close()


@pytest_asyncio.fixture
async def fake_svc() -> ItemService:
    """ItemService wired to a non-GitHub adapter (FakeAdapter)."""
    return ItemService(adapter=FakeAdapter(), clock=_clock)


async def test_github_sync_dispatches_to_adapter(gh_svc: ItemService) -> None:
    result = (await github_sync(gh_svc)).model_dump()
    assert result["ok"] is True
    assert "duration_ms" in result
    assert isinstance(result["duration_ms"], int)


async def test_github_sync_status_returns_diagnostic_snapshot(
    gh_svc: ItemService,
) -> None:
    status = (await github_sync_status(gh_svc)).model_dump()
    assert status["backend"] == "github"
    assert status["owner"] == "o"
    assert status["repo"] == "r"
    assert status["items_cached"] == 0
    assert status["milestones_cached"] == 0
    assert status["labels_cached"] == 0
    assert "ratelimit_remaining" in status
    assert "last_sync_at" in status


async def test_github_sync_rejects_non_github_backend(
    fake_svc: ItemService,
) -> None:
    with pytest.raises(AdapterError) as ei:
        await github_sync(fake_svc)
    assert ei.value.backend == "github"


async def test_github_sync_status_rejects_non_github_backend(
    fake_svc: ItemService,
) -> None:
    with pytest.raises(AdapterError) as ei:
        await github_sync_status(fake_svc)
    assert ei.value.backend == "github"
