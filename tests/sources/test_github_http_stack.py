"""GitHubSource goes through the shared HTTP base: one TLS context, translated errors."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.adapters.http_base import shared_tls_context
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.sources.github.source import GitHubSource
from tests.databases import make_cache
from tests.providers._context import source_context

_API = "https://api.github.com"
_URL = "https://github.com/acme/r/issues/1"


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache) -> GitHubSource:
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_login = "me"
    settings.github_owners = "acme/r"
    return GitHubSource(source_context(cache, "github", settings))


async def test_list_comments_translates_a_transport_error(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url=_API) as mock:
        mock.get("/repos/acme/r/issues/1/comments").mock(side_effect=httpx.ConnectError("down"))
        with pytest.raises(AdapterError, match="cannot reach GitHub"):
            await src.list_comments(external_id="acme/r#1", external_url=_URL, limit=5)


async def test_list_comments_translates_a_body_that_is_not_json(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url=_API) as mock:
        mock.get("/repos/acme/r/issues/1/comments").mock(return_value=Response(200, text="<html"))
        with pytest.raises(AdapterError, match="not JSON"):
            await src.list_comments(external_id="acme/r#1", external_url=_URL, limit=5)


async def test_search_remote_translates_a_transport_error(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url=_API) as mock:
        mock.get("/search/issues").mock(side_effect=httpx.ReadTimeout("slow"))
        with pytest.raises(AdapterError):
            await src.search_remote("x", 5)


async def test_import_remote_translates_a_transport_error(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url=_API) as mock:
        mock.get("/repos/acme/r/issues/1").mock(side_effect=httpx.ConnectError("down"))
        with pytest.raises(AdapterError):
            await src.import_remote("acme/r#1")


async def test_reads_and_writes_use_the_shared_tls_context(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    verify: list[object] = []
    real = httpx.AsyncClient

    def spy(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        verify.append(kwargs.get("verify"))
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", spy)
    src = _source(cache)
    with respx.mock(base_url=_API) as mock:
        mock.patch("/repos/acme/r/issues/1").mock(return_value=Response(200, json={}))
        mock.get("/search/issues").mock(return_value=Response(200, json={"items": []}))
        await src.mark_done(external_id="acme/r#1", external_url=_URL)
        await src.search_remote("x", 5)
    await src.close()
    assert verify and all(v is shared_tls_context() for v in verify)


def _comments(first: int, count: int) -> list[dict[str, object]]:
    return [
        {"user": {"login": "ana"}, "body": f"c{n}", "created_at": f"2026-01-01T00:{n % 60:02d}:00Z"}
        for n in range(first, first + count)
    ]


def _page_of(request: httpx.Request) -> Response:
    """A thread of 230 comments, 100 a page: pages 1-2 full, page 3 holds c200-c229."""
    page = int(request.url.params.get("page", "1"))
    last = f'<{_API}/repos/acme/r/issues/1/comments?per_page=100&page=3>; rel="last"'
    return Response(
        200, json=_comments((page - 1) * 100, 100 if page < 3 else 30), headers={"Link": last}
    )


async def test_list_comments_returns_the_newest_oldest_first(cache: UnifiedCache) -> None:
    with respx.mock(base_url=_API) as mock:
        route = mock.get("/repos/acme/r/issues/1/comments").mock(side_effect=_page_of)
        found = await _source(cache).list_comments(
            external_id="acme/r#1", external_url=_URL, limit=50
        )
    assert [c.body for c in found] == [f"c{n}" for n in range(180, 230)]
    assert [int(call.request.url.params["page"]) for call in route.calls] == [1, 3, 2]


async def test_a_short_thread_is_read_in_one_request(cache: UnifiedCache) -> None:
    with respx.mock(base_url=_API) as mock:
        route = mock.get("/repos/acme/r/issues/1/comments").mock(
            return_value=Response(200, json=_comments(0, 3))
        )
        found = await _source(cache).list_comments(
            external_id="acme/r#1", external_url=_URL, limit=2
        )
    assert [c.body for c in found] == ["c1", "c2"]
    assert route.call_count == 1


@pytest.mark.parametrize(("limit", "sent"), [(0, "1"), (5, "5"), (1000, "100")])
async def test_search_remote_clamps_the_page_size(
    cache: UnifiedCache, limit: int, sent: str
) -> None:
    with respx.mock(base_url=_API) as mock:
        route = mock.get("/search/issues").mock(return_value=Response(200, json={"items": []}))
        await _source(cache).search_remote("x", limit)
    assert route.calls.last.request.url.params["per_page"] == sent


async def test_search_remote_without_owners_searches_nothing(cache: UnifiedCache) -> None:
    src = _source(cache)
    src._owners_raw = ""
    with respx.mock(base_url=_API, assert_all_called=False) as mock:
        route = mock.get("/search/issues").mock(return_value=Response(200, json={"items": []}))
        assert await src.search_remote("x", 5) == []
    assert not route.called


def _issue(repo: str, number: int) -> dict[str, Any]:
    return {
        "number": number,
        "title": f"{repo} {number}",
        "repository_url": f"{_API}/repos/{repo}",
        "html_url": f"https://github.com/{repo}/issues/{number}",
        "state": "open",
    }


@pytest.mark.parametrize(
    "typed", ["repo:evil/x bug", "bug org:evil", "user:evil bug", "REPO:evil/x"]
)
async def test_search_remote_stays_inside_the_configured_owners(
    cache: UnifiedCache, typed: str
) -> None:
    """GitHub ORs repeated repo:/org:/user: qualifiers, so typed ones would widen the search
    past the configured owners: they are dropped, and a hit outside them is never returned."""
    src = _source(cache)
    with respx.mock(base_url=_API) as mock:
        route = mock.get("/search/issues").mock(
            return_value=Response(200, json={"items": [_issue("evil/x", 1), _issue("acme/r", 2)]})
        )
        hits = await src.search_remote(typed, 5)
    query = route.calls.last.request.url.params["q"]
    assert "evil" not in query.lower() and "repo:acme/r" in query
    assert [h.external_id for h in hits] == ["acme/r#2"]


async def test_scope_words_inside_quotes_are_left_as_typed(cache: UnifiedCache) -> None:
    src = _source(cache)
    with respx.mock(base_url=_API) as mock:
        route = mock.get("/search/issues").mock(return_value=Response(200, json={"items": []}))
        await src.search_remote('label:"sync repo:foo" crash', 5)
    query = route.calls.last.request.url.params["q"]
    assert query.startswith('label:"sync repo:foo" crash is:issue') and "repo:acme/r" in query
