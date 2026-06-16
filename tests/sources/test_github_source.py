from __future__ import annotations

import pytest
import respx
from httpx import Response

from notesmcp.aggregator.provider import SyncResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github import GitHubSource

_ISSUE = {
    "id": 123,
    "number": 42,
    "html_url": "https://github.com/owner/repo/issues/42",
    "title": "Hello",
    "body": "World",
    "state": "open",
    "assignees": [{"login": "Lokesh-Tallapaneni"}],
    "labels": [],
    "created_at": "2026-06-01T00:00:00Z",
    "updated_at": "2026-06-02T00:00:00Z",
    "milestone": None,
    "pull_request": None,
}


@pytest.fixture
async def cache(tmp_path):
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_github_sync_upserts_assigned_to_me(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.github_token = "ghp_test"
    settings.github_owners = "owner"
    src = GitHubSource(cache=cache, settings=settings)
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(return_value=Response(200, json=[_ISSUE]))
        result = await src.sync(since=None, identity="Lokesh-Tallapaneni")
    assert isinstance(result, SyncResult)
    assert result.outcome == "ok"
    assert result.items_upserted == 1
    rows = await cache.find_items_raw(source="github")
    assert len(rows) == 1
    assert rows[0]["external_id"] == "owner/repo#42"
    assert rows[0]["assigned_to_me"] == 1
    assert rows[0]["external_url"] == _ISSUE["html_url"]


@pytest.mark.asyncio
async def test_github_sync_refuses_when_ratelimit_zero(cache: UnifiedCache) -> None:
    """When ratelimit_remaining drops to zero, sync must refuse rather than 429."""
    settings = Settings()
    settings.github_token = "ghp_test"
    settings.github_owners = "owner"
    src = GitHubSource(cache=cache, settings=settings)
    # Force ratelimit_remaining to 0 (test-only access; the prod path drains
    # naturally via _record_rate_limit on real responses).
    src._ratelimit_remaining = 0
    result = await src.sync(since=None, identity="Lokesh-Tallapaneni")
    assert result.outcome == "failed"
    assert "rate limit" in (result.error or "").lower() or result.error in {"AdapterError"}


@pytest.mark.asyncio
async def test_github_sync_not_assigned_marks_zero(cache: UnifiedCache) -> None:
    issue = {**_ISSUE, "assignees": [{"login": "someone-else"}]}
    settings = Settings()
    settings.github_token = "ghp_test"
    settings.github_owners = "owner"
    src = GitHubSource(cache=cache, settings=settings)
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(return_value=Response(200, json=[issue]))
        await src.sync(since=None, identity="Lokesh-Tallapaneni")
    rows = await cache.find_items_raw(source="github")
    assert len(rows) == 1
    assert rows[0]["assigned_to_me"] == 0
