"""GitHub lists a repo's assignable users and writes stored mentions as plain @login."""

from __future__ import annotations

import json

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github.source import GitHubSource
from tests.databases import make_cache
from tests.providers._context import source_context

_URL = "https://github.com/owner/repo/issues/42"
_EID = "owner/repo#42"


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> GitHubSource:
    s = Settings()
    s.github_token = SecretStr("ghp_test")
    s.github_owners = "owner"
    return GitHubSource(source_context(cache, "github", s))


async def test_list_people_paginates_assignees(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/owner/repo/assignees", params={"per_page": "100", "page": "2"}).mock(
            return_value=Response(200, json=[{"login": "asha"}])
        )
        mock.get("/repos/owner/repo/assignees", params={"per_page": "100"}).mock(
            return_value=Response(
                200,
                json=[{"login": "octo"}],
                headers={
                    "Link": "<https://api.github.com/repos/owner/repo/assignees?per_page=100"
                    '&page=2>; rel="next"'
                },
            )
        )
        people = await src.list_people(project_external_id="owner/repo")
    assert [p.person_id for p in people] == ["octo", "asha"]


async def test_comment_token_becomes_at_login(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.post("/repos/owner/repo/issues/42/comments").mock(
            return_value=Response(
                201,
                json={"id": 1, "user": {"login": "me"}, "body": "x", "created_at": "2026-12-09"},
            )
        )
        await src.add_comment(
            external_id=_EID, external_url=_URL, body="cc @[Octo Cat](person:octo) `@[a](person:b)`"
        )
    sent = json.loads(route.calls.last.request.content)["body"]
    assert sent == "cc @octo `@[a](person:b)`"


async def test_body_token_becomes_at_login(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.patch("/repos/owner/repo/issues/42").mock(return_value=Response(200, json={}))
        await src.set_body(external_id=_EID, external_url=_URL, body="ask @[octo](person:octo)")
    assert json.loads(route.calls.last.request.content)["body"] == "ask @octo"


def test_a_body_is_cached_as_github_reads_it_back(cache: UnifiedCache) -> None:
    # The next sync reads "@octo"; caching the token would show it as an upstream change.
    src = _make_source(cache)
    assert src.body_as_read_back("cc @[Octo Cat](person:octo) `@[X](person:x)`") == (
        "cc @octo `@[X](person:x)`"
    )
