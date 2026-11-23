"""GitHubSource Link: rel=next pagination regression tests (Bug 21)."""

from __future__ import annotations

import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github import GitHubSource, _parse_next_link


def _issue(number: int, repo_full: str) -> dict[str, object]:
    return {
        "id": number * 100,
        "number": number,
        "html_url": f"https://github.com/{repo_full}/issues/{number}",
        "title": f"issue {number}",
        "body": "",
        "state": "open",
        "assignees": [],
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


def _make_source(cache: UnifiedCache) -> GitHubSource:
    settings = Settings()
    settings.github_token = "ghp_test"
    settings.github_owners = "owner"
    return GitHubSource(cache=cache, settings=settings)


def test_parse_next_link_extracts_next_only() -> None:
    header = (
        '<https://api.github.com/x?page=2>; rel="next", '
        '<https://api.github.com/x?page=5>; rel="last"'
    )
    assert _parse_next_link(header) == "https://api.github.com/x?page=2"


def test_parse_next_link_returns_none_for_last_page() -> None:
    header = '<https://api.github.com/x?page=1>; rel="prev"'
    assert _parse_next_link(header) is None
    assert _parse_next_link(None) is None
    assert _parse_next_link("") is None


@pytest.mark.asyncio
async def test_sync_repo_follows_link_to_second_page(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    page1 = [_issue(1, "owner/repo"), _issue(2, "owner/repo")]
    page2 = [_issue(3, "owner/repo")]
    page2_url = "https://api.github.com/repos/owner/repo/issues?page=2"
    link_header = f'<{page2_url}>; rel="next"'
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues", params={"state": "all", "per_page": "100"}).mock(
            return_value=Response(200, json=page1, headers={"Link": link_header})
        )
        mock.get(page2_url).mock(return_value=Response(200, json=page2))
        result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok"
    assert result.items_upserted == 3
    rows = await cache.find_item_rows(source="github")
    external_ids = {r["external_id"] for r in rows}
    assert external_ids == {"owner/repo#1", "owner/repo#2", "owner/repo#3"}


@pytest.mark.asyncio
async def test_resolve_repos_follows_link_to_second_page(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    page1_repos = [{"full_name": "owner/foo"}, {"full_name": "owner/bar"}]
    page2_repos = [{"full_name": "owner/baz"}]
    page2_url = "https://api.github.com/users/owner/repos?page=2"
    link_header = f'<{page2_url}>; rel="next"'
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos", params={"per_page": "100"}).mock(
            return_value=Response(200, json=page1_repos, headers={"Link": link_header})
        )
        mock.get(page2_url).mock(return_value=Response(200, json=page2_repos))
        async with src._http() as http:
            repos = await src._resolve_repos(http, "owner")
    assert repos == ["owner/foo", "owner/bar", "owner/baz"]
