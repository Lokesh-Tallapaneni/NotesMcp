"""GitHubSource Link: rel=next pagination regression tests (Bug 21)."""

from __future__ import annotations

from datetime import datetime

import httpx
import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github.source import GitHubSource
from tests.databases import make_cache
from tests.providers._context import source_context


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
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> GitHubSource:
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    return GitHubSource(source_context(cache, "github", settings))


class _FakeIssues:
    """GitHub's issue list: ascending ``updated_at``, inclusive ``since``, numbered pages."""

    def __init__(self, stamps: dict[int, str], page_size: int = 2) -> None:
        self.stamps = stamps
        self.page_size = page_size
        self.requests = 0
        self.after_first: dict[int, str] = {}

    def __call__(self, request: httpx.Request) -> Response:
        self.requests += 1
        since = request.url.params.get("since")
        page_no = int(request.url.params.get("page", "1"))
        ordered = sorted(self.stamps, key=lambda n: (self.stamps[n], n))
        if since is not None:
            floor = datetime.fromisoformat(since.replace("Z", "+00:00"))
            ordered = [
                n
                for n in ordered
                if datetime.fromisoformat(self.stamps[n].replace("Z", "+00:00")) >= floor
            ]
        start = (page_no - 1) * self.page_size
        chunk = ordered[start : start + self.page_size]
        body = [{**_issue(n, "owner/repo"), "updated_at": self.stamps[n]} for n in chunk]
        headers = {}
        if start + self.page_size < len(ordered):
            nxt = request.url.copy_merge_params({"page": str(page_no + 1)})
            headers["Link"] = f'<{nxt}>; rel="next"'
        if self.requests == 1:
            self.stamps.update(self.after_first)
        return Response(200, json=body, headers=headers)


async def _sync_with(cache: UnifiedCache, fake: _FakeIssues) -> set[str]:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get(url__regex=r".*/repos/owner/repo/issues.*").mock(side_effect=fake)
        result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok"
    return {r["external_id"] for r in await cache.find_item_rows(source="github")}


@pytest.mark.asyncio
async def test_sync_repo_reads_past_the_first_page(cache: UnifiedCache) -> None:
    fake = _FakeIssues({n: f"2026-06-0{n}T00:00:00Z" for n in (1, 2, 3)})
    found = await _sync_with(cache, fake)
    assert found == {"owner/repo#1", "owner/repo#2", "owner/repo#3"}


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
        repos = await src._resolve_repos("owner")
    assert repos == ["owner/foo", "owner/bar", "owner/baz"]


@pytest.mark.asyncio
async def test_an_issue_updated_mid_sync_does_not_hide_another(cache: UnifiedCache) -> None:
    fake = _FakeIssues({n: f"2026-06-0{n}T00:00:00Z" for n in (1, 2, 3, 4)})
    fake.after_first = {1: "2026-06-09T00:00:00Z"}
    found = await _sync_with(cache, fake)
    assert found == {f"owner/repo#{n}" for n in (1, 2, 3, 4)}


@pytest.mark.asyncio
async def test_more_issues_than_a_page_at_one_instant_are_all_read(cache: UnifiedCache) -> None:
    fake = _FakeIssues({n: "2026-06-02T00:00:00Z" for n in range(1, 6)})
    found = await _sync_with(cache, fake)
    assert found == {f"owner/repo#{n}" for n in range(1, 6)}
    assert fake.requests < 10
