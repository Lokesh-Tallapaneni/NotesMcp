from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github.source import GitHubSource, _closing_refs, _parent_ref
from tests.databases import make_cache
from tests.providers._context import source_context


def _issue(number: int, **extra: object) -> dict[str, object]:
    return {
        "id": number,
        "number": number,
        "html_url": f"https://github.com/owner/repo/issues/{number}",
        "title": f"Issue {number}",
        "body": "",
        "state": "open",
        "assignees": [],
        "labels": [],
        "created_at": "2026-06-01T00:00:00Z",
        "updated_at": "2026-06-02T00:00:00Z",
        "pull_request": None,
        **extra,
    }


def _dependency(number: int, repo: str = "owner/repo") -> dict[str, object]:
    return {
        "number": number,
        "title": f"Dep {number}",
        "html_url": f"https://github.com/{repo}/issues/{number}",
        "repository": {"full_name": repo},
    }


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _sync(cache: UnifiedCache, issues: list[dict[str, object]], mock_extra=None) -> None:
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    src = GitHubSource(source_context(cache, "github", settings))
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(return_value=Response(200, json=issues))
        if mock_extra:
            mock_extra(mock)
        result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok", result.error


async def _row(cache: UnifiedCache, number: int) -> dict[str, object]:
    row = await cache.get_item_by_external(source="github", external_id=f"owner/repo#{number}")
    assert row is not None
    return row


def test_parent_ref_parses_api_url() -> None:
    ref = _parent_ref("https://api.github.com/repos/owner/repo/issues/7")
    assert ref is not None
    assert ref.external_id == "owner/repo#7"
    assert ref.url == "https://github.com/owner/repo/issues/7"
    assert _parent_ref(None) is None


def test_closing_refs_defaults_to_current_repo() -> None:
    refs = _closing_refs("Closes #12 and fixes other/lib#3. Mentions #99 only.", "owner/repo")
    assert {r.external_id for r in refs} == {"owner/repo#12", "other/lib#3"}


async def test_sub_issue_parent_and_dependencies(cache: UnifiedCache) -> None:
    issues = [
        _issue(1),
        _issue(
            2,
            parent_issue_url="https://api.github.com/repos/owner/repo/issues/1",
            issue_dependencies_summary={
                "blocked_by": 1,
                "blocking": 1,
                "total_blocked_by": 1,
                "total_blocking": 1,
            },
        ),
        _issue(3, issue_dependencies_summary={"blocked_by": 0, "blocking": 1}),
        _issue(4, issue_dependencies_summary={"blocked_by": 1, "blocking": 0}),
    ]

    def extra(mock: respx.MockRouter) -> None:
        mock.get("/repos/owner/repo/issues/2/dependencies/blocked_by").mock(
            return_value=Response(200, json=[_dependency(3)])
        )
        mock.get("/repos/owner/repo/issues/2/dependencies/blocking").mock(
            return_value=Response(200, json=[_dependency(4)])
        )
        mock.get("/repos/owner/repo/issues/3/dependencies/blocking").mock(
            return_value=Response(200, json=[_dependency(2)])
        )
        mock.get("/repos/owner/repo/issues/4/dependencies/blocked_by").mock(
            return_value=Response(200, json=[_dependency(2)])
        )

    await _sync(cache, issues, extra)
    two = await _row(cache, 2)
    one = await _row(cache, 1)
    three = await _row(cache, 3)
    four = await _row(cache, 4)
    assert two["parent_item_id"] == one["id"]
    assert await cache.list_blockers(item_id=str(two["id"])) == [three["id"]]
    assert await cache.list_blocked_by(item_id=str(two["id"])) == [four["id"]]


async def test_dependency_endpoints_are_skipped_when_summary_is_zero(cache: UnifiedCache) -> None:
    # No dependency routes are mocked: a request to one would fail the sync.
    await _sync(
        cache,
        [_issue(1, issue_dependencies_summary={"blocked_by": 0, "blocking": 0})],
    )


async def test_closes_reference_becomes_implements_link(cache: UnifiedCache) -> None:
    await _sync(cache, [_issue(5, body="Closes #6"), _issue(6)])
    five, six = await _row(cache, 5), await _row(cache, 6)
    links = await cache.list_links_from(str(five["id"]))
    assert [(r["to_item_id"], r["link_type"]) for r in links] == [(six["id"], "implements")]


async def test_cross_repo_dependency_creates_placeholder(cache: UnifiedCache) -> None:
    issues = [_issue(2, issue_dependencies_summary={"blocked_by": 1, "blocking": 0})]

    def extra(mock: respx.MockRouter) -> None:
        mock.get("/repos/owner/repo/issues/2/dependencies/blocked_by").mock(
            return_value=Response(200, json=[_dependency(9, repo="other/lib")])
        )

    await _sync(cache, issues, extra)
    ghost = await cache.get_item_by_external(source="github", external_id="other/lib#9")
    assert ghost is not None and ghost["is_placeholder"] == 1
    assert ghost["title"] == "Dep 9"
    assert ghost["external_url"] == "https://github.com/other/lib/issues/9"


async def test_a_closing_reference_outside_the_configured_repos_makes_no_placeholder(
    cache: UnifiedCache,
) -> None:
    await _sync(cache, [_issue(2, body="Fixes stranger/elsewhere#3 and closes #7")])
    assert (
        await cache.get_item_by_external(source="github", external_id="stranger/elsewhere#3")
        is None
    )
    inside = await cache.get_item_by_external(source="github", external_id="owner/repo#7")
    assert inside is not None and inside["is_placeholder"] == 1


async def test_a_placeholder_nothing_references_is_removed(cache: UnifiedCache) -> None:
    await _sync(cache, [_issue(2, body="closes #7")])
    assert await cache.remove_orphan_placeholders(source="github") == []
    await _sync(cache, [_issue(2, body="no references any more")])
    gone = await cache.remove_orphan_placeholders(source="github")
    assert len(gone) == 1
    assert await cache.get_item_by_external(source="github", external_id="owner/repo#7") is None
    assert await cache.get_item_by_external(source="github", external_id="owner/repo#2") is not None
