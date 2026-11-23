"""GitHubSource.handle_webhook — signature, event filtering, payload extraction."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.github import GitHubSource


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> GitHubSource:
    settings = Settings()
    settings.github_token = "ghp_test"
    settings.github_owners = "owner"
    return GitHubSource(cache=cache, settings=settings)


def _sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


_ISSUE_PAYLOAD = {
    "action": "assigned",
    "issue": {"number": 42, "title": "Hi"},
    "repository": {"full_name": "owner/repo"},
}


@pytest.mark.asyncio
async def test_handle_webhook_verifies_signature(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    body = json.dumps(_ISSUE_PAYLOAD).encode()
    headers = {"X-GitHub-Event": "issues", "X-Hub-Signature-256": "sha256=deadbeef"}
    result = await src.handle_webhook(headers=headers, body=body, secret="s3cret")
    assert result["accepted"] is False
    assert result["triggered_sync"] is False
    assert "signature" in result["detail"].lower()


@pytest.mark.asyncio
async def test_handle_webhook_valid_signature(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    body = json.dumps(_ISSUE_PAYLOAD).encode()
    headers = {
        "X-GitHub-Event": "issues",
        "X-Hub-Signature-256": _sign("s3cret", body),
    }
    result = await src.handle_webhook(headers=headers, body=body, secret="s3cret")
    assert result["accepted"] is True
    assert result["triggered_sync"] is True
    # external_id format must match GitHubSource._upsert_issue:
    # "{owner}/{repo}#{number}" so multi-repo deliveries can't collide.
    assert result["changed_item_ids"] == ["owner/repo#42"]
    assert "event=issues" in result["detail"]


@pytest.mark.asyncio
async def test_handle_webhook_ignored_event(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    body = json.dumps({"ref": "refs/heads/main"}).encode()
    headers = {
        "X-GitHub-Event": "push",
        "X-Hub-Signature-256": _sign("s3cret", body),
    }
    result = await src.handle_webhook(headers=headers, body=body, secret="s3cret")
    assert result["accepted"] is True
    assert result["triggered_sync"] is False
    assert result["changed_item_ids"] == []
    assert "ignored" in result["detail"]


@pytest.mark.asyncio
async def test_handle_webhook_no_secret_logs_but_does_not_block_at_provider(
    cache: UnifiedCache,
) -> None:
    """Provider-level behavior is unchanged when no secret is passed;
    the receiver route is now the gatekeeper that refuses the webhook
    when the provider declares a webhook_secret but it's unset."""
    src = _make_source(cache)
    body = json.dumps(_ISSUE_PAYLOAD).encode()
    headers = {"X-GitHub-Event": "issues"}
    result = await src.handle_webhook(headers=headers, body=body, secret=None)
    assert result["accepted"] is True
    assert result["triggered_sync"] is True
    # external_id now composite (owner/repo#number) — see Bug 1 fix.
    assert result["changed_item_ids"] == ["owner/repo#42"]


@pytest.mark.asyncio
async def test_handle_webhook_pull_request_event(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    payload = {
        "action": "review_requested",
        "pull_request": {"number": 7},
        "repository": {"full_name": "owner/repo"},
    }
    body = json.dumps(payload).encode()
    headers = {"X-GitHub-Event": "pull_request"}
    result = await src.handle_webhook(headers=headers, body=body, secret=None)
    assert result["accepted"] is True
    assert result["triggered_sync"] is True
    assert result["changed_item_ids"] == ["owner/repo#7"]


@pytest.mark.asyncio
async def test_handle_webhook_malformed_json(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    body = b"not-json"
    headers = {"X-GitHub-Event": "issues"}
    result = await src.handle_webhook(headers=headers, body=body, secret=None)
    assert result["accepted"] is False
    assert "json" in result["detail"].lower()


async def _cached_issue(cache: UnifiedCache, number: int = 42) -> None:
    await cache.upsert_item(
        id=f"01GH0000000000000000000{number:03d}",
        source="github",
        external_id=f"owner/repo#{number}",
        title="Hi",
    )


async def _github_ids(cache: UnifiedCache) -> set[str]:
    rows = await cache.find_item_rows(source="github", include_archived=True)
    return {str(r["external_id"]) for r in rows}


def _deliver(action: str, *, number: int = 42) -> bytes:
    return json.dumps({**_ISSUE_PAYLOAD, "action": action, "issue": {"number": number}}).encode()


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["deleted", "transferred"])
async def test_a_signed_delete_webhook_removes_the_issue(cache: UnifiedCache, action: str) -> None:
    await _cached_issue(cache, 42)
    await _cached_issue(cache, 43)
    body = _deliver(action)
    headers = {"X-GitHub-Event": "issues", "X-Hub-Signature-256": _sign("s3cret", body)}
    result = await _make_source(cache).handle_webhook(headers=headers, body=body, secret="s3cret")
    assert result["accepted"] is True
    assert result["triggered_sync"] is False
    assert await _github_ids(cache) == {"owner/repo#43"}


@pytest.mark.asyncio
async def test_an_unsigned_delete_webhook_removes_nothing(cache: UnifiedCache) -> None:
    await _cached_issue(cache)
    result = await _make_source(cache).handle_webhook(
        headers={"X-GitHub-Event": "issues"}, body=_deliver("deleted"), secret=None
    )
    assert result["triggered_sync"] is True
    assert await _github_ids(cache) == {"owner/repo#42"}


@pytest.mark.asyncio
async def test_a_badly_signed_delete_webhook_removes_nothing(cache: UnifiedCache) -> None:
    await _cached_issue(cache)
    headers = {"X-GitHub-Event": "issues", "X-Hub-Signature-256": "sha256=deadbeef"}
    result = await _make_source(cache).handle_webhook(
        headers=headers, body=_deliver("deleted"), secret="s3cret"
    )
    assert result["accepted"] is False
    assert await _github_ids(cache) == {"owner/repo#42"}


@pytest.mark.asyncio
async def test_other_issue_actions_do_not_delete(cache: UnifiedCache) -> None:
    await _cached_issue(cache)
    body = _deliver("closed")
    headers = {"X-GitHub-Event": "issues", "X-Hub-Signature-256": _sign("s3cret", body)}
    result = await _make_source(cache).handle_webhook(headers=headers, body=body, secret="s3cret")
    assert result["triggered_sync"] is True
    assert await _github_ids(cache) == {"owner/repo#42"}


@pytest.mark.asyncio
async def test_deleting_an_uncached_issue_is_harmless(cache: UnifiedCache) -> None:
    body = _deliver("deleted", number=999)
    headers = {"X-GitHub-Event": "issues", "X-Hub-Signature-256": _sign("s3cret", body)}
    result = await _make_source(cache).handle_webhook(headers=headers, body=body, secret="s3cret")
    assert result["accepted"] is True


@pytest.mark.asyncio
async def test_handle_webhook_non_ascii_signature_is_refused_not_raised(
    cache: UnifiedCache,
) -> None:
    src = _make_source(cache)
    body = json.dumps(_ISSUE_PAYLOAD).encode()
    headers = {"X-GitHub-Event": "issues", "X-Hub-Signature-256": "sha256=\u00e9\u00e9"}
    result = await src.handle_webhook(headers=headers, body=body, secret="s3cret")
    assert result["accepted"] is False
    assert "signature" in result["detail"].lower()
