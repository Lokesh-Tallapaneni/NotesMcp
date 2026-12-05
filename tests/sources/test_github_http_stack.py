"""GitHubSource goes through the shared HTTP base: one TLS context, translated errors."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx
from httpx import Response

from notesmcp.adapters._http_base import shared_tls_context
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.sources.github import GitHubSource

_API = "https://api.github.com"
_URL = "https://github.com/acme/r/issues/1"


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _source(cache: UnifiedCache) -> GitHubSource:
    settings = Settings()
    settings.github_token = "ghp_test"
    settings.github_login = "me"
    settings.github_owners = "acme/r"
    return GitHubSource(cache=cache, settings=settings)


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
