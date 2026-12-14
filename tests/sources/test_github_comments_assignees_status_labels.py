"""Write-through tests for new github remote ops: comments, assignees,
status (state_reason), labels.
"""

from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, ValidationError
from notesmcp.providers.contract import Comment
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


@pytest.mark.asyncio
async def test_add_comment_posts_to_comments_endpoint(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.post("/repos/owner/repo/issues/42/comments").mock(
            return_value=Response(
                201,
                json={
                    "id": 1,
                    "user": {"login": "octocat"},
                    "body": "LGTM",
                    "created_at": "2026-03-01T10:00:00Z",
                },
            )
        )
        posted = await src.add_comment(external_id=_EID, external_url=_URL, body="LGTM")
    assert route.called
    assert posted == Comment(author="octocat", body="LGTM", created_at="2026-03-01T10:00:00Z")
    body = route.calls.last.request.content.decode()
    assert '"body"' in body and "LGTM" in body


@pytest.mark.asyncio
async def test_add_comment_empty_body_rejected(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.add_comment(external_id=_EID, external_url=_URL, body="   ")


@pytest.mark.asyncio
async def test_set_assignee_login_adds_without_replacing_others(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        add = mock.post("/repos/owner/repo/issues/42/assignees").mock(
            return_value=Response(201, json={"number": 42})
        )
        replace = mock.patch("/repos/owner/repo/issues/42")
        await src.set_assignee(external_id=_EID, external_url=_URL, assignee="octocat")
    assert add.calls.last.request.content.decode().replace(" ", "") == '{"assignees":["octocat"]}'
    assert not replace.called


@pytest.mark.asyncio
async def test_set_assignee_none_clears_all(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.patch("/repos/owner/repo/issues/42").mock(
            return_value=Response(200, json={"number": 42})
        )
        await src.set_assignee(external_id=_EID, external_url=_URL, assignee=None)
    body = route.calls.last.request.content.decode()
    assert '"assignees":[]' in body.replace(" ", "")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value,expect_state,expect_reason",
    [
        ("completed", "closed", "completed"),
        ("not_planned", "closed", "not_planned"),
        ("reopened", "open", "reopened"),
    ],
)
async def test_set_remote_status_maps_to_state_and_reason(
    cache: UnifiedCache, value: str, expect_state: str, expect_reason: str
) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.patch("/repos/owner/repo/issues/42").mock(
            return_value=Response(200, json={"number": 42})
        )
        await src.set_remote_status(external_id=_EID, external_url=_URL, status=value)
    body = route.calls.last.request.content.decode()
    assert expect_state in body
    assert expect_reason in body


@pytest.mark.asyncio
async def test_set_remote_status_rejects_unknown_value(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.set_remote_status(external_id=_EID, external_url=_URL, status="frobnicate")


@pytest.mark.asyncio
async def test_add_remote_label_posts(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.post("/repos/owner/repo/issues/42/labels").mock(
            return_value=Response(200, json=[{"name": "bug"}])
        )
        await src.add_remote_label(external_id=_EID, external_url=_URL, label="bug")
    body = route.calls.last.request.content.decode()
    assert "bug" in body


@pytest.mark.asyncio
async def test_remove_remote_label_deletes_url_encoded(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        # Name with a space must be URL-encoded in the path.
        route = mock.delete("/repos/owner/repo/issues/42/labels/in%20progress").mock(
            return_value=Response(200, json=[])
        )
        await src.remove_remote_label(external_id=_EID, external_url=_URL, label="in progress")
    assert route.called


@pytest.mark.asyncio
async def test_remove_remote_label_404_is_success(cache: UnifiedCache) -> None:
    """GitHub returns 404 when the label isn't on the issue. We treat that as
    success — the post-condition is the same as a 200."""
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.delete("/repos/owner/repo/issues/42/labels/wontfix").mock(
            return_value=Response(404, json={"message": "label not found"})
        )
        # Must not raise.
        await src.remove_remote_label(external_id=_EID, external_url=_URL, label="wontfix")


@pytest.mark.asyncio
async def test_remove_remote_label_500_raises(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.delete("/repos/owner/repo/issues/42/labels/bug").mock(return_value=Response(500))
        with pytest.raises(AdapterError):
            await src.remove_remote_label(external_id=_EID, external_url=_URL, label="bug")


@pytest.mark.asyncio
async def test_add_remote_label_empty_rejected(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.add_remote_label(external_id=_EID, external_url=_URL, label="  ")


@pytest.mark.asyncio
async def test_set_remote_status_rejects_duplicate(cache: UnifiedCache) -> None:
    """``duplicate`` is GraphQL-only; REST PATCH does not accept it."""
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.set_remote_status(external_id=_EID, external_url=_URL, status="duplicate")


@pytest.mark.asyncio
async def test_set_assignee_missing_external_url_raises(cache: UnifiedCache) -> None:
    """external_url=None can't resolve owner/repo — must raise loudly."""
    src = _make_source(cache)
    with pytest.raises(AdapterError):
        await src.set_assignee(external_id=_EID, external_url=None, assignee="octocat")


@pytest.mark.asyncio
async def test_add_remote_label_unicode_name_round_trips(cache: UnifiedCache) -> None:
    """Unicode label names must percent-encode losslessly."""
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.post("/repos/owner/repo/issues/42/labels").mock(
            return_value=Response(200, json=[{"name": "needs-🔧"}])
        )
        await src.add_remote_label(external_id=_EID, external_url=_URL, label="needs-🔧")
    body = route.calls.last.request.content.decode("utf-8")
    assert "needs-" in body
    assert "🔧" in body
