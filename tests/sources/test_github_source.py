from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.providers.contract import SyncResult
from notesmcp.sources.github.source import GitHubSource
from tests.databases import make_cache
from tests.providers._context import source_context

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
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_github_sync_upserts_assigned_to_me(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    src = GitHubSource(source_context(cache, "github", settings))
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(return_value=Response(200, json=[_ISSUE]))
        result = await src.sync(since=None, identity="Lokesh-Tallapaneni")
    assert isinstance(result, SyncResult)
    assert result.outcome == "ok"
    assert result.items_upserted == 1
    rows = await cache.find_item_rows(source="github")
    assert len(rows) == 1
    assert rows[0]["external_id"] == "owner/repo#42"
    assert rows[0]["assigned_to_me"] == 1
    assert rows[0]["external_url"] == _ISSUE["html_url"]


@pytest.mark.asyncio
async def test_github_sync_refuses_when_ratelimit_zero(cache: UnifiedCache) -> None:
    """When ratelimit_remaining drops to zero, sync must refuse rather than 429."""
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    src = GitHubSource(source_context(cache, "github", settings))
    # Force ratelimit_remaining to 0 (test-only access; the prod path drains
    # naturally via _record_rate_limit on real responses).
    src._client._ratelimit_remaining = 0
    result = await src.sync(since=None, identity="Lokesh-Tallapaneni")
    assert result.outcome == "failed"
    assert "rate limit" in (result.error or "").lower() or result.error in {"AdapterError"}


@pytest.mark.asyncio
async def test_github_sync_not_assigned_marks_zero(cache: UnifiedCache) -> None:
    issue = {**_ISSUE, "assignees": [{"login": "someone-else"}]}
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    src = GitHubSource(source_context(cache, "github", settings))
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(return_value=Response(200, json=[issue]))
        await src.sync(since=None, identity="Lokesh-Tallapaneni")
    rows = await cache.find_item_rows(source="github")
    assert len(rows) == 1
    assert rows[0]["assigned_to_me"] == 0


@pytest.mark.asyncio
async def test_github_sync_emits_repo_project_and_assigns_item(cache: UnifiedCache) -> None:
    """Each repo gets one project row; issues link to it via project_id."""
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    src = GitHubSource(source_context(cache, "github", settings))
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(return_value=Response(200, json=[_ISSUE]))
        await src.sync(since=None, identity="Lokesh-Tallapaneni")
    projects = await cache.list_project_rows(source="github")
    assert len(projects) == 1
    assert projects[0]["external_id"] == "owner/repo"
    assert projects[0]["name"] == "owner/repo"
    rows = await cache.find_item_rows(source="github")
    assert rows[0]["project_id"] == projects[0]["id"]


@pytest.mark.asyncio
async def test_github_sync_extracts_metadata_and_labels(cache: UnifiedCache) -> None:
    """Issue metadata lands in raw_payload; labels become real tags."""
    import json as _json

    issue = {
        **_ISSUE,
        "labels": [
            {"name": "bug"},
            {"name": "high-priority"},
            {"name": "  "},  # blank, must be skipped
            "string-label-should-be-ignored",  # not a dict, skipped
        ],
        "user": {"login": "issue-reporter"},
        "milestone": {"title": "v1.0"},
        "state_reason": "completed",
        "comments": 7,
    }
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    src = GitHubSource(source_context(cache, "github", settings))
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(return_value=Response(200, json=[issue]))
        await src.sync(since=None, identity="Lokesh-Tallapaneni")
    rows = await cache.find_item_rows(source="github")
    meta = _json.loads(str(rows[0]["raw_payload"]))
    assert meta["state"] == "open"
    assert meta["reason"] == "completed"
    assert meta["milestone"] == "v1.0"
    assert meta["comments"] == 7
    assert meta["work_item_type"] == "Issue"
    assert meta["assignee"]["displayName"] == "Lokesh-Tallapaneni"
    assert meta["created_by"]["displayName"] == "issue-reporter"
    item_tags = await cache.get_item_tag_ids(str(rows[0]["id"]))
    assert len(item_tags) == 2  # bug + high-priority; blank and non-dict skipped
    names = sorted(t["name"] for t in await cache.list_tag_rows())
    assert names == ["bug", "high-priority"]


@pytest.mark.asyncio
async def test_github_sync_reuses_existing_project_row(cache: UnifiedCache) -> None:
    """A second sync must not create a duplicate project for the same repo."""
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    src = GitHubSource(source_context(cache, "github", settings))
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(return_value=Response(200, json=[_ISSUE]))
        await src.sync(since=None, identity="Lokesh-Tallapaneni")
        first = await cache.list_project_rows(source="github")
        # Second sync, fresh source instance — the per-instance cache is empty
        # so this exercises the by-external_id lookup path.
        src2 = GitHubSource(source_context(cache, "github", settings))
        await src2.sync(since=None, identity="Lokesh-Tallapaneni")
    second = await cache.list_project_rows(source="github")
    assert [p["id"] for p in first] == [p["id"] for p in second]
