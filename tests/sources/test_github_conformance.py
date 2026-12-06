"""GitHubSource against the shared source contract, with a respx fake of the GitHub API."""

from __future__ import annotations

from typing import Any

import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github.source import GitHubSource
from tests.providers._context import source_context
from tests.sources._conformance import SourceConformance

_API = "https://api.github.com"


def _issue(number: int) -> dict[str, Any]:
    return {
        "number": number,
        "html_url": f"https://github.com/o/r/issues/{number}",
        "title": f"issue {number}",
        "body": "",
        "state": "open",
        "assignees": [],
        "labels": [],
        "created_at": "2026-06-01T00:00:00Z",
        "updated_at": f"2026-06-0{number}T00:00:00Z",
        "pull_request": None,
    }


class TestGitHubConformance(SourceConformance):
    source_name = "github"
    identity = "me"
    expected_external_ids = frozenset({"o/r#1", "o/r#2"})

    def make_source(self, cache: UnifiedCache) -> GitHubSource:
        settings = Settings()
        settings.github_token = SecretStr("ghp_test")
        settings.github_login = "me"
        settings.github_owners = "o/r"
        return GitHubSource(source_context(cache, "github", settings))

    def upstream(self) -> respx.MockRouter:
        router = respx.mock(base_url=_API, assert_all_called=False)
        router.get("/repos/o/r/issues").mock(
            return_value=Response(200, json=[_issue(1), _issue(2)])
        )
        return router

    def failing_upstream(self) -> respx.MockRouter:
        router = respx.mock(base_url=_API, assert_all_called=False)
        router.get("/repos/o/r/issues").mock(return_value=Response(500, json={}))
        return router
