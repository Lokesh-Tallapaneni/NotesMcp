"""GitHubSource sync scope: private repos, per-repo failures, removed config, reset, done_at."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github.source import GitHubSource
from tests.databases import make_cache
from tests.providers._context import source_context

_API = "https://api.github.com"
_T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class _Clock:
    def __init__(self) -> None:
        self.now = _T0

    def __call__(self) -> datetime:
        return self.now


def _issue(repo: str, number: int, **extra: Any) -> dict[str, Any]:
    return {
        "number": number,
        "html_url": f"https://github.com/{repo}/issues/{number}",
        "title": f"{repo} {number}",
        "body": "",
        "state": "open",
        "assignees": [],
        "labels": [],
        "created_at": "2026-06-01T00:00:00Z",
        "updated_at": "2026-06-02T00:00:00Z",
        "pull_request": None,
        **extra,
    }


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache, owners: str, *, login: str = "me", clock: Any = None) -> Any:
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_login = login
    settings.github_owners = owners
    if clock is None:
        return GitHubSource(source_context(cache, "github", settings))
    return GitHubSource(source_context(cache, "github", settings, clock=clock))


async def _external_ids(cache: UnifiedCache) -> set[str]:
    rows = await cache.find_item_rows(source="github", include_archived=True)
    return {str(r["external_id"]) for r in rows}


async def test_own_login_lists_private_repos_through_user_repos(cache: UnifiedCache) -> None:
    src = _source(cache, "Me")
    with respx.mock(base_url=_API) as mock:
        own = mock.get("/user/repos").mock(
            return_value=Response(200, json=[{"full_name": "me/secret", "private": True}])
        )
        mock.get("/repos/me/secret/issues").mock(
            return_value=Response(200, json=[_issue("me/secret", 1)])
        )
        result = await src.sync(since=None, identity="me")
    assert result.outcome == "ok"
    assert own.calls.last.request.url.params["affiliation"] == "owner"
    assert await _external_ids(cache) == {"me/secret#1"}
    assert (await src.backend_info())["repos_synced"] == ["me/secret"]


async def test_an_organisation_lists_all_repos_through_orgs(cache: UnifiedCache) -> None:
    src = _source(cache, "acme")
    with respx.mock(base_url=_API) as mock:
        mock.get("/users/acme").mock(return_value=Response(200, json={"type": "Organization"}))
        org = mock.get("/orgs/acme/repos").mock(
            return_value=Response(200, json=[{"full_name": "acme/internal"}])
        )
        mock.get("/repos/acme/internal/issues").mock(return_value=Response(200, json=[]))
        result = await src.sync(since=None, identity="me")
    assert result.outcome == "ok"
    assert org.calls.last.request.url.params["type"] == "all"


async def test_another_user_falls_back_to_public_repos(cache: UnifiedCache) -> None:
    src = _source(cache, "someone")
    with respx.mock(base_url=_API) as mock:
        mock.get("/users/someone").mock(return_value=Response(200, json={"type": "User"}))
        public = mock.get("/users/someone/repos").mock(
            return_value=Response(200, json=[{"full_name": "someone/pub"}])
        )
        mock.get("/repos/someone/pub/issues").mock(return_value=Response(200, json=[]))
        await src.sync(since=None, identity="me")
    assert public.called


async def test_one_failing_repo_does_not_stop_the_others(cache: UnifiedCache) -> None:
    src = _source(cache, "acme/broken,acme/fine")
    with respx.mock(base_url=_API) as mock:
        mock.get("/repos/acme/broken/issues").mock(return_value=Response(404))
        mock.get("/repos/acme/fine/issues").mock(
            return_value=Response(200, json=[_issue("acme/fine", 7)])
        )
        result = await src.sync(since=None, identity="me")
        status = src.sync_state()
    assert result.outcome == "partial"
    # It read everything it could: synced, so one bad name does not re-sync all every tick.
    assert status.last_sync_at is not None
    assert await _external_ids(cache) == {"acme/fine#7"}
    assert status.last_error is not None and "acme/broken" in status.last_error
    assert "acme/fine" not in status.last_error
    info = await src.backend_info()
    assert info["repos_synced"] == ["acme/fine"]
    assert list(info["repos_failed"]) == ["acme/broken"]


async def test_every_repo_failing_fails_the_sync(cache: UnifiedCache) -> None:
    src = _source(cache, "acme/broken")
    with respx.mock(base_url=_API) as mock:
        mock.get("/repos/acme/broken/issues").mock(return_value=Response(404))
        result = await src.sync(since=None, identity="me")
    assert result.outcome == "failed"
    assert "acme/broken" in (result.error or "")
    # A run that read nothing is not a sync: the source stays due and its card never-synced.
    assert src.sync_state().last_sync_at is None


async def test_a_clean_sync_clears_the_previous_repo_error(cache: UnifiedCache) -> None:
    src = _source(cache, "acme/flaky")
    with respx.mock(base_url=_API) as mock:
        route = mock.get("/repos/acme/flaky/issues")
        route.mock(return_value=Response(500))
        await src.sync(since=None, identity="me")
        route.mock(return_value=Response(200, json=[]))
        result = await src.sync(since=None, identity="me")
    assert result.outcome == "ok"
    assert src.sync_state().last_error is None


async def test_items_of_a_repo_no_longer_configured_are_purged(cache: UnifiedCache) -> None:
    src = _source(cache, "acme/kept,acme/dropped")
    with respx.mock(base_url=_API) as mock:
        mock.get("/repos/acme/kept/issues").mock(
            return_value=Response(200, json=[_issue("acme/kept", 1)])
        )
        mock.get("/repos/acme/dropped/issues").mock(
            return_value=Response(200, json=[_issue("acme/dropped", 2)])
        )
        await src.sync(since=None, identity="me")
        assert await _external_ids(cache) == {"acme/kept#1", "acme/dropped#2"}
        src = _source(cache, "acme/kept")
        result = await src.sync(since=None, identity="me")
    assert result.outcome == "ok"
    assert result.items_deleted == 1
    assert await _external_ids(cache) == {"acme/kept#1"}


async def test_a_partial_sync_purges_nothing(cache: UnifiedCache) -> None:
    src = _source(cache, "acme/kept,acme/dropped")
    with respx.mock(base_url=_API) as mock:
        mock.get("/repos/acme/kept/issues").mock(
            return_value=Response(200, json=[_issue("acme/kept", 1)])
        )
        mock.get("/repos/acme/dropped/issues").mock(
            return_value=Response(200, json=[_issue("acme/dropped", 2)])
        )
        await src.sync(since=None, identity="me")
        src = _source(cache, "acme/kept,acme/broken")
        mock.get("/repos/acme/broken/issues").mock(return_value=Response(500))
        result = await src.sync(since=None, identity="me")
    assert result.outcome == "partial"
    assert await _external_ids(cache) == {"acme/kept#1", "acme/dropped#2"}


async def test_sync_resumes_once_the_rate_limit_has_reset(cache: UnifiedCache) -> None:
    clock = _Clock()
    src = _source(cache, "acme/r", clock=clock)
    src._client._ratelimit_remaining = 0
    src._client._ratelimit_reset_wallclock = _T0 + timedelta(minutes=10)
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        route = mock.get("/repos/acme/r/issues").mock(return_value=Response(200, json=[]))
        clock.now = _T0 + timedelta(minutes=9)
        refused = await src.sync(since=None, identity="me")
        assert refused.outcome == "failed" and "rate limit" in (refused.error or "")
        assert not route.called
        clock.now = _T0 + timedelta(minutes=10)
        resumed = await src.sync(since=None, identity="me")
    assert resumed.outcome == "ok" and route.called


async def test_unknown_reset_time_keeps_refusing(cache: UnifiedCache) -> None:
    src = _source(cache, "acme/r")
    src._client._ratelimit_remaining = 0
    result = await src.sync(since=None, identity="me")
    assert result.outcome == "failed" and "rate limit" in (result.error or "")


async def test_closed_at_becomes_done_at(cache: UnifiedCache) -> None:
    src = _source(cache, "acme/r")
    issue = _issue("acme/r", 3, state="closed", closed_at="2026-06-03T10:00:00Z")
    await src._upsert_issue(issue, "me", repo_full="acme/r")
    row = await cache.get_item_by_external(source="github", external_id="acme/r#3")
    assert row is not None and row["done"] == 1
    assert row["done_at"].startswith("2026-06-03T10:00:00")


async def test_a_closed_issue_without_closed_at_keeps_the_stored_done_at(
    cache: UnifiedCache,
) -> None:
    src = _source(cache, "acme/r")
    closed = _issue("acme/r", 3, state="closed", closed_at="2026-06-03T10:00:00Z")
    await src._upsert_issue(closed, "me", repo_full="acme/r")
    await src._upsert_issue(_issue("acme/r", 3, state="closed"), "me", repo_full="acme/r")
    row = await cache.get_item_by_external(source="github", external_id="acme/r#3")
    assert row is not None and row["done_at"].startswith("2026-06-03T10:00:00")


async def test_reopening_clears_done_at(cache: UnifiedCache) -> None:
    src = _source(cache, "acme/r")
    closed = _issue("acme/r", 3, state="closed", closed_at="2026-06-03T10:00:00Z")
    await src._upsert_issue(closed, "me", repo_full="acme/r")
    await src._upsert_issue(_issue("acme/r", 3), "me", repo_full="acme/r")
    row = await cache.get_item_by_external(source="github", external_id="acme/r#3")
    assert row is not None and row["done"] == 0 and row["done_at"] is None


@pytest.mark.parametrize(("assignee", "expected"), [("me", 1), ("other", 0)])
async def test_import_remote_uses_the_configured_identity(
    cache: UnifiedCache, assignee: str, expected: int
) -> None:
    src = _source(cache, "acme/r")
    issue = _issue("acme/r", 5, assignees=[{"login": assignee}])
    with respx.mock(base_url=_API) as mock:
        mock.get("/repos/acme/r/issues/5").mock(return_value=Response(200, json=issue))
        await src.import_remote("acme/r#5")
    row = await cache.get_item_by_external(source="github", external_id="acme/r#5")
    assert row is not None and row["assigned_to_me"] == expected


async def test_connect_check_names_a_missing_repo(cache: UnifiedCache) -> None:
    src = _source(cache, "acme,acme/gone")
    with respx.mock(base_url=_API) as mock:
        mock.get("/user").mock(return_value=Response(200, json={"login": "me"}))
        mock.get("/users/acme").mock(return_value=Response(200, json={"type": "Organization"}))
        mock.get("/repos/acme/gone").mock(return_value=Response(404))
        health = await src.health_check()
    assert health.healthy is False
    assert health.exc_class is not None and "acme/gone" in health.exc_class


async def test_connect_check_passes_when_every_entry_is_visible(cache: UnifiedCache) -> None:
    src = _source(cache, "acme,acme/here")
    with respx.mock(base_url=_API) as mock:
        mock.get("/user").mock(return_value=Response(200, json={"login": "me"}))
        mock.get("/users/acme").mock(return_value=Response(200, json={"type": "Organization"}))
        mock.get("/repos/acme/here").mock(return_value=Response(200, json={}))
        health = await src.health_check()
    assert health.healthy is True


async def test_an_issue_stored_meanwhile_keeps_its_id_and_gets_the_labels(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sync and import can both mint an id for one issue; the edges follow the stored row."""
    from notesmcp.sources.github import source as github_module

    src = _source(cache, "acme/r")
    await src._upsert_issue(_issue("acme/r", 7), "me", repo_full="acme/r")
    stored = await cache.get_item_by_external(source="github", external_id="acme/r#7")
    assert stored is not None

    async def mint_a_second_id(
        store: object, external_id: str, remote_key: str | None = None
    ) -> str:
        return "01J0000000000000000000LOST"

    monkeypatch.setattr(github_module, "resolve_or_mint", mint_a_second_id)
    labelled = _issue("acme/r", 7, labels=[{"name": "urgent"}])
    await src._upsert_issue(labelled, "me", repo_full="acme/r")
    names = await cache.get_tag_names_for_items([str(stored["id"])])
    assert names.get(str(stored["id"])) == ["urgent"]


async def test_an_issue_is_stored_whole_or_not_at_all(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.sources.github import source as github

    async def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("crash while linking relations")

    monkeypatch.setattr(github, "apply_relations", fail)
    src = _source(cache, "acme/r")
    with pytest.raises(RuntimeError):
        await src._upsert_issue(_issue("acme/r", 4), "me", repo_full="acme/r")
    assert await _external_ids(cache) == set()
