"""Importing one GitHub issue is limited to the owners and repositories this server reads."""

from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.sources.github.source import GitHubSource
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_github_source import _ISSUE


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache, owners: str) -> GitHubSource:
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = owners
    return GitHubSource(source_context(cache, "github", settings))


@pytest.mark.parametrize("owners", ["owner", "Owner", "owner/repo", "acme, owner"])
async def test_an_issue_under_a_configured_owner_or_repo_imports(
    cache: UnifiedCache, owners: str
) -> None:
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/repos/owner/repo/issues/42").mock(return_value=Response(200, json=_ISSUE))
        item_id = await _source(cache, owners).import_remote("owner/repo#42")
    assert item_id


@pytest.mark.parametrize("owners", ["someone-else", "owner/other-repo", ""])
async def test_an_issue_outside_the_configured_scope_is_refused_without_a_request(
    cache: UnifiedCache, owners: str
) -> None:
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        route = mock.get("/repos/owner/repo/issues/42").mock(
            return_value=Response(200, json=_ISSUE)
        )
        with pytest.raises(ValidationError) as err:
            await _source(cache, owners).import_remote("owner/repo#42")
    assert not route.called
    assert "not one of the GitHub owners" in str(err.value.reason)


@pytest.mark.parametrize(
    "external_id",
    ["owner/repo", "owner/repo#x", "owner/../etc#1", "owner/repo/extra#1", "owner repo#1", "#1"],
)
async def test_a_malformed_reference_is_refused_with_an_example(
    cache: UnifiedCache, external_id: str
) -> None:
    with pytest.raises(ValidationError) as err:
        await _source(cache, "owner").import_remote(external_id)
    assert "owner/repo#number" in str(err.value.reason)


async def test_a_pull_request_is_refused(cache: UnifiedCache) -> None:
    pr = {**_ISSUE, "pull_request": {"url": "https://api.github.com/repos/owner/repo/pulls/42"}}
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/repos/owner/repo/issues/42").mock(return_value=Response(200, json=pr))
        with pytest.raises(ValidationError, match="pull request"):
            await _source(cache, "owner").import_remote("owner/repo#42")
    assert await cache.get_item_by_external(source="github", external_id="owner/repo#42") is None
