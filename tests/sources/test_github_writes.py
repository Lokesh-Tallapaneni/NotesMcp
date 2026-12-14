"""Remote write-through tests for GitHubSource."""

from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, ValidationError
from notesmcp.sources.github.source import GitHubSource
from tests.databases import make_cache
from tests.providers._context import source_context

_URL = "https://github.com/owner/repo/issues/42"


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
    settings.github_owners = "owner"
    return GitHubSource(source_context(cache, "github", settings))


@pytest.mark.asyncio
async def test_mark_done_patches_state_closed(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.patch("/repos/owner/repo/issues/42").mock(
            return_value=Response(200, json={"number": 42, "state": "closed"})
        )
        await src.mark_done(external_id="42", external_url=_URL)
    assert route.called
    body = route.calls.last.request.content.decode()
    assert '"state"' in body
    assert '"closed"' in body


@pytest.mark.asyncio
async def test_mark_undone_patches_state_open(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.patch("/repos/owner/repo/issues/42").mock(
            return_value=Response(200, json={"number": 42, "state": "open"})
        )
        await src.mark_undone(external_id="42", external_url=_URL)
    assert route.called
    assert '"open"' in route.calls.last.request.content.decode()


@pytest.mark.asyncio
async def test_set_body_patches_body(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.patch("/repos/owner/repo/issues/42").mock(
            return_value=Response(200, json={"number": 42})
        )
        await src.set_body(external_id="42", external_url=_URL, body="new body")
    body = route.calls.last.request.content.decode()
    assert '"body"' in body
    assert "new body" in body


@pytest.mark.asyncio
async def test_http_500_raises_adapter_error(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.patch("/repos/owner/repo/issues/42").mock(return_value=Response(500))
        with pytest.raises(AdapterError) as ei:
            await src.mark_done(external_id="42", external_url=_URL)
    assert ei.value.backend == "github"


@pytest.mark.asyncio
async def test_missing_external_url_raises_adapter_error(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(AdapterError):
        await src.mark_done(external_id="42", external_url=None)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [301, 302, 307])
async def test_a_redirected_write_is_a_failure(cache: UnifiedCache, status: int) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.patch("/repos/owner/repo/issues/42").mock(
            return_value=Response(
                status, headers={"Location": "https://api.github.com/repositories/9/issues/42"}
            )
        )
        with pytest.raises(AdapterError, match=rf"failed: {status} \(moved to"):
            await src.mark_done(external_id="42", external_url=_URL)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [301, 304])
async def test_a_redirected_comment_or_label_delete_is_a_failure(
    cache: UnifiedCache, status: int
) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.post("/repos/owner/repo/issues/42/comments").mock(return_value=Response(status))
        mock.delete("/repos/owner/repo/issues/42/labels/bug").mock(return_value=Response(status))
        with pytest.raises(AdapterError, match=f"failed: {status}"):
            await src.add_comment(external_id="42", external_url=_URL, body="hi")
        with pytest.raises(AdapterError, match=f"failed: {status}"):
            await src.remove_remote_label(external_id="42", external_url=_URL, label="bug")


@pytest.mark.asyncio
async def test_a_422_is_a_validation_error(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    refusal = {
        "message": "Validation Failed",
        "errors": [{"resource": "Issue", "code": "invalid", "field": "assignees"}],
    }
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.post("/repos/owner/repo/issues/42/comments").mock(
            return_value=Response(422, json=refusal)
        )
        with pytest.raises(ValidationError, match="Validation Failed") as ei:
            await src.add_comment(external_id="42", external_url=_URL, body="hi")
    assert ei.value.field == "payload"


@pytest.mark.asyncio
async def test_a_2xx_write_still_succeeds(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.post("/repos/owner/repo/issues/42/comments").mock(
            return_value=Response(201, json={"user": {"login": "me"}, "body": "hi"})
        )
        assert (await src.add_comment(external_id="42", external_url=_URL, body="hi")).body == "hi"
