"""GitHubSource multi-repo issue-number collision regression tests (Bug 1)."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github.source import GitHubSource
from tests.databases import make_cache
from tests.providers._context import source_context


def _sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _issue(number: int, html_url: str, title: str) -> dict[str, object]:
    return {
        "id": number * 100,
        "number": number,
        "html_url": html_url,
        "title": title,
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
    settings.github_owners = "acme"
    return GitHubSource(source_context(cache, "github", settings))


@pytest.mark.asyncio
async def test_two_repos_same_issue_number_dont_collide(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    # Same issue number 42 in two different repos.
    issue_foo = _issue(42, "https://github.com/acme/foo/issues/42", "foo issue")
    issue_bar = _issue(42, "https://github.com/acme/bar/issues/42", "bar issue")
    await src._upsert_issue(issue_foo, identity=None, repo_full="acme/foo")
    await src._upsert_issue(issue_bar, identity=None, repo_full="acme/bar")
    rows = await cache.find_item_rows(source="github")
    external_ids = {r["external_id"] for r in rows}
    assert external_ids == {"acme/foo#42", "acme/bar#42"}
    titles_by_id = {r["external_id"]: r["title"] for r in rows}
    assert titles_by_id["acme/foo#42"] == "foo issue"
    assert titles_by_id["acme/bar#42"] == "bar issue"


@pytest.mark.asyncio
async def test_handle_webhook_emits_composite_external_id(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    payload = {
        "action": "opened",
        "issue": {"number": 42},
        "repository": {"full_name": "acme/foo"},
    }
    body = json.dumps(payload).encode()
    headers = {"X-GitHub-Event": "issues"}
    result = await src.handle_webhook(
        headers={**headers, "X-Hub-Signature-256": _sign("s3cret", body)},
        body=body,
        secret="s3cret",
    )
    assert result["accepted"] is True
    assert result["triggered_sync"] is True
    assert result["changed_item_ids"] == ["acme/foo#42"]


@pytest.mark.asyncio
async def test_handle_webhook_missing_repository_is_rejected(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    payload = {"action": "opened", "issue": {"number": 42}}
    body = json.dumps(payload).encode()
    headers = {"X-GitHub-Event": "issues"}
    result = await src.handle_webhook(
        headers={**headers, "X-Hub-Signature-256": _sign("s3cret", body)},
        body=body,
        secret="s3cret",
    )
    assert result["accepted"] is True
    assert result["triggered_sync"] is False
    assert result["changed_item_ids"] == []
