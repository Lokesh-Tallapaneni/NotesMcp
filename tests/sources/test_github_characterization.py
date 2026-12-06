"""GitHubSource behaviours carried over from the legacy GitHubAdapter sync and status tests."""

from __future__ import annotations

from typing import Any

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github.source import GitHubSource
from tests.providers._context import source_context

_API = "https://api.github.com"


def _issue(number: int, **extra: Any) -> dict[str, Any]:
    return {
        "number": number,
        "html_url": f"https://github.com/o/r/issues/{number}",
        "title": f"issue {number}",
        "body": "",
        "state": "open",
        "assignees": [],
        "labels": [],
        "created_at": "2026-06-01T00:00:00Z",
        "updated_at": "2026-06-02T00:00:00Z",
        "pull_request": None,
        **extra,
    }


def _labels(*names: str) -> list[dict[str, Any]]:
    return [{"id": 1000 + i, "name": n} for i, n in enumerate(names)]


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache) -> GitHubSource:
    settings = Settings()
    settings.github_token = SecretStr("ghp_secret_token")
    settings.github_login = "me"
    settings.github_owners = "o/r"
    return GitHubSource(source_context(cache, "github", settings))


async def _sync(src: GitHubSource, *responses: Response) -> respx.Route:
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        route = mock.get("/repos/o/r/issues").mock(side_effect=list(responses))
        for _ in responses:
            await src.sync(since=None, identity="me")
    return route


async def _row(cache: UnifiedCache, number: int) -> dict[str, Any]:
    row = await cache.get_item_by_external(source="github", external_id=f"o/r#{number}")
    assert row is not None
    return row


async def _tag_names(cache: UnifiedCache, item_id: str) -> set[str]:
    ids = set(await cache.get_item_tag_ids(item_id))
    return {str(t["name"]) for t in await cache.list_tag_rows() if t["id"] in ids}


async def test_pull_requests_listed_with_issues_are_not_cached(cache: UnifiedCache) -> None:
    pr = _issue(2, title="a PR", pull_request={"url": "https://example/pr"})
    await _sync(_source(cache), Response(200, json=[_issue(1), pr]))
    rows = await cache.find_item_rows(source="github", include_archived=True)
    assert [r["external_id"] for r in rows] == ["o/r#1"]


async def test_a_later_sync_asks_only_for_issues_changed_since_the_last_one(
    cache: UnifiedCache,
) -> None:
    route = await _sync(_source(cache), Response(200, json=[_issue(1)]), Response(200, json=[]))
    first, second = (call.request.url.params for call in route.calls)
    assert "since" not in first
    assert second["since"] == "2026-06-02T00:00:00Z"


async def test_a_milestone_is_kept_as_metadata_and_the_issue_stays_in_its_repo_project(
    cache: UnifiedCache,
) -> None:
    orphan = _issue(1, milestone={"id": 999, "number": 42, "title": "ghost"})
    await _sync(_source(cache), Response(200, json=[orphan]))
    projects = await cache.list_project_rows(source="github")
    assert [p["external_id"] for p in projects] == ["o/r"]
    row = await _row(cache, 1)
    assert row["project_id"] == projects[0]["id"]
    assert '"milestone": "ghost"' in str(row["raw_payload"])


async def test_shared_labels_become_one_tag_each_linked_per_issue(cache: UnifiedCache) -> None:
    issues = [
        _issue(1, labels=_labels("tag-0", "tag-1", "tag-2")),
        _issue(2, labels=_labels("tag-1", "tag-3")),
        _issue(3, labels=_labels("tag-0", "tag-4")),
    ]
    await _sync(_source(cache), Response(200, json=issues))
    assert sorted(t["name"] for t in await cache.list_tag_rows()) == [
        "tag-0",
        "tag-1",
        "tag-2",
        "tag-3",
        "tag-4",
    ]
    assert await _tag_names(cache, str((await _row(cache, 1))["id"])) == {
        "tag-0",
        "tag-1",
        "tag-2",
    }
    assert await _tag_names(cache, str((await _row(cache, 2))["id"])) == {"tag-1", "tag-3"}
    assert await _tag_names(cache, str((await _row(cache, 3))["id"])) == {"tag-0", "tag-4"}


async def test_a_label_dropped_upstream_is_unlinked_on_the_next_sync(cache: UnifiedCache) -> None:
    await _sync(
        _source(cache),
        Response(200, json=[_issue(1, labels=_labels("bug", "urgent"))]),
        Response(200, json=[_issue(1, labels=_labels("bug"), updated_at="2026-06-03T00:00:00Z")]),
    )
    assert await _tag_names(cache, str((await _row(cache, 1))["id"])) == {"bug"}


@pytest.mark.parametrize("body", [None, ""])
async def test_an_issue_without_a_body_is_stored_with_an_empty_body(
    cache: UnifiedCache, body: str | None
) -> None:
    await _sync(_source(cache), Response(200, json=[_issue(1, body=body)]))
    assert (await _row(cache, 1))["body"] == ""


@pytest.mark.parametrize("state", ["open", "closed"])
async def test_every_synced_issue_is_a_task(cache: UnifiedCache, state: str) -> None:
    await _sync(_source(cache), Response(200, json=[_issue(1, state=state)]))
    assert (await _row(cache, 1))["is_task"] == 1


async def test_sync_status_before_any_sync_is_empty(cache: UnifiedCache) -> None:
    status = await _source(cache).sync_status()
    assert status.name == "github"
    assert status.items_cached == 0
    assert status.last_sync_at is None
    assert status.ratelimit_remaining is None


async def test_sync_status_reports_the_rate_limit_github_returned(cache: UnifiedCache) -> None:
    src = _source(cache)
    headers = {"X-RateLimit-Remaining": "4998", "X-RateLimit-Reset": "1800000000"}
    await _sync(src, Response(200, json=[_issue(1)], headers=headers))
    status = await src.sync_status()
    assert status.ratelimit_remaining == 4998
    assert status.ratelimit_resets_at is not None


async def test_backend_info_names_the_login_and_never_the_token(cache: UnifiedCache) -> None:
    info = await _source(cache).backend_info()
    assert info["backend"] == "github"
    assert info["is_remote"] is True
    assert info["identity"] == {"login": "me"}
    assert "ghp_secret_token" not in repr(info)
