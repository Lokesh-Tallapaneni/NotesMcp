"""GitHub issues deleted, transferred or under a renamed repository leave the cache."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github.source import GitHubSource
from tests.databases import make_cache
from tests.providers._context import source_context


def _issue(number: int, node_id: str | None = None) -> dict[str, object]:
    return {
        "id": number,
        **({"node_id": node_id} if node_id else {}),
        "number": number,
        "html_url": f"https://github.com/owner/x/issues/{number}",
        "title": f"issue {number}",
        "body": "",
        "state": "open",
        "assignees": [],
        "labels": [],
        "created_at": "2026-06-01T00:00:00Z",
        "updated_at": f"2026-06-01T00:{number:02d}:00Z",
        "milestone": None,
        "pull_request": None,
    }


class _Owner:
    """One owner's repositories and their issues, changeable between runs."""

    def __init__(self) -> None:
        self.repos: dict[str, list[int]] = {"alpha": [1, 2, 3], "beta": [1]}
        self.fail_listing = False
        # GitHub's node_id belongs to the issue, not to the repository's current name.
        self.node_ids = False
        self.first_name: dict[str, str] = {}

    def rename(self, old: str, new: str) -> None:
        self.repos[new] = self.repos.pop(old)
        self.first_name[new] = self.first_name.pop(old, old)

    def _node(self, repo: str, number: int) -> str | None:
        return f"I_{self.first_name.get(repo, repo)}_{number}" if self.node_ids else None

    def repo_list(self, request: httpx.Request) -> Response:
        return Response(200, json=[{"full_name": f"owner/{r}"} for r in self.repos])

    def issues(self, request: httpx.Request) -> Response:
        repo = request.url.path.split("/")[3]
        if self.fail_listing and "since" not in request.url.params:
            return Response(500, json={"message": "boom"})
        since = request.url.params.get("since")
        numbers = self.repos.get(repo, [])
        body = [
            _issue(n, self._node(repo, n))
            for n in numbers
            if since is None or _issue(n)["updated_at"] >= since
        ]
        return Response(200, json=body)


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def cache(tmp_path) -> AsyncIterator[UnifiedCache]:  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _run(src: GitHubSource, owner: _Owner, cache: UnifiedCache) -> set[str]:
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(side_effect=owner.repo_list)
        mock.get(url__regex=r".*/repos/owner/[a-z]+/issues.*").mock(side_effect=owner.issues)
        result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok", result.error
    return {r["external_id"] for r in await cache.find_item_rows(source="github")}


def _source(cache: UnifiedCache, clock: _Clock) -> GitHubSource:
    settings = Settings(github_token="ghp_test", github_owners="owner")
    return GitHubSource(source_context(cache, "github", settings, clock=clock))


async def test_deleted_transferred_and_renamed_issues_leave_after_the_next_listing(
    cache: UnifiedCache,
) -> None:
    owner, clock = _Owner(), _Clock()
    src = _source(cache, clock)
    first = await _run(src, owner, cache)
    assert first == {"owner/alpha#1", "owner/alpha#2", "owner/alpha#3", "owner/beta#1"}

    owner.repos["alpha"] = [1, 3]  # #2 deleted or transferred away
    owner.repos["gamma"] = owner.repos.pop("beta")  # beta renamed to gamma
    clock.now += timedelta(hours=7)
    assert await _run(src, owner, cache) == {"owner/alpha#1", "owner/alpha#3", "owner/gamma#1"}


async def test_the_listing_runs_at_most_every_six_hours(cache: UnifiedCache) -> None:
    owner, clock = _Owner(), _Clock()
    src = _source(cache, clock)
    await _run(src, owner, cache)
    owner.repos["alpha"] = [1, 3]
    clock.now += timedelta(hours=1)
    assert "owner/alpha#2" in await _run(src, owner, cache)
    clock.now += timedelta(hours=6)
    assert "owner/alpha#2" not in await _run(src, owner, cache)


async def test_a_failed_listing_removes_nothing_and_the_sync_still_succeeds(
    cache: UnifiedCache,
) -> None:
    owner, clock = _Owner(), _Clock()
    src = _source(cache, clock)
    await _run(src, owner, cache)
    owner.repos["alpha"] = [1, 3]
    owner.fail_listing = True
    clock.now += timedelta(hours=7)
    assert "owner/alpha#2" in await _run(src, owner, cache)


async def _ids(cache: UnifiedCache) -> dict[str, str]:
    return {
        str(r["external_id"]): str(r["id"]) for r in await cache.find_item_rows(source="github")
    }


async def test_a_renamed_repository_keeps_its_issues_and_their_local_data(
    cache: UnifiedCache,
) -> None:
    owner, clock = _Owner(), _Clock()
    owner.node_ids = True
    src = _source(cache, clock)
    await _run(src, owner, cache)
    before = await _ids(cache)
    await cache.set_priority(before["owner/beta#1"], "high")

    owner.rename("beta", "gamma")
    clock.now += timedelta(hours=7)
    await _run(src, owner, cache)
    after = await _ids(cache)

    assert set(after) == {"owner/alpha#1", "owner/alpha#2", "owner/alpha#3", "owner/gamma#1"}
    assert after["owner/gamma#1"] == before["owner/beta#1"]
    assert (await cache.get_priorities([after["owner/gamma#1"]])) == {
        after["owner/gamma#1"]: "high"
    }


async def test_items_from_before_node_ids_get_one_and_survive_a_later_rename(
    cache: UnifiedCache,
) -> None:
    owner, clock = _Owner(), _Clock()
    src = _source(cache, clock)
    await _run(src, owner, cache)
    legacy = await _ids(cache)

    owner.node_ids = True  # the server now reads node_id; the rows have none yet
    clock.now += timedelta(hours=7)
    await _run(src, owner, cache)
    assert await _ids(cache) == legacy

    owner.rename("beta", "gamma")
    clock.now += timedelta(hours=7)
    await _run(src, owner, cache)
    assert (await _ids(cache))["owner/gamma#1"] == legacy["owner/beta#1"]
