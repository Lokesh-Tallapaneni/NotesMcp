"""Unit tests for AzureSource.mark_done using the discovered done state."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from notesmcp.adapters.http_base import HttpClientBase
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.sources.azure.source import AzureSource
from tests.databases import make_cache
from tests.providers._context import source_context


class _RealRules(HttpClientBase):
    """Borrows the real status rule so the fake cannot drift from it."""

    _BACKEND = "azure"


class _FakeAzureClient:
    """Capture-only stand-in for `AzureClient` for write-path assertions."""

    def __init__(self) -> None:
        self.patched: list[tuple[str, list[dict[str, Any]]]] = []
        self.ratelimit_remaining: int | None = None
        self.ratelimit_resets_at: float | None = None

    def require_ok(self, resp: httpx.Response, what: str) -> None:
        _RealRules.require_ok(self, resp, what)  # type: ignore[arg-type]

    async def open(self) -> None:  # pragma: no cover — never called here
        pass

    async def close(self) -> None:  # pragma: no cover
        pass

    async def patch_json_patch(
        self,
        path: str,
        *,
        ops: list[dict[str, Any]],
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        self.patched.append((path, ops))
        return httpx.Response(200, json={})


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> tuple[AzureSource, _FakeAzureClient]:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    src = AzureSource(source_context(cache, "azure", settings))
    fake = _FakeAzureClient()
    src._client = fake  # type: ignore[assignment]
    src._opened = True
    return src, fake


@pytest.mark.asyncio
async def test_mark_done_uses_seeded_default_done_state(cache: UnifiedCache) -> None:
    src, fake = _make_source(cache)
    src._done_states = frozenset({"Done"})
    src._default_done_state = "Done"
    await src.mark_done(external_id="42", external_url=None)
    assert fake.patched == [
        (
            "/wit/workitems/42",
            [{"op": "add", "path": "/fields/System.State", "value": "Done"}],
        )
    ]


@pytest.mark.asyncio
async def test_mark_done_prefers_closed_when_present(cache: UnifiedCache) -> None:
    src, fake = _make_source(cache)
    src._done_states = frozenset({"Closed", "Done"})
    src._default_done_state = "Closed"
    await src.mark_done(external_id="42", external_url=None)
    assert fake.patched[-1][1][0]["value"] == "Closed"


@pytest.mark.asyncio
async def test_mark_done_raises_when_default_state_unknown(cache: UnifiedCache) -> None:
    src, fake = _make_source(cache)
    # Probe failed: read-path fallback kept, write-path explicitly unset.
    assert src._default_done_state is None
    with pytest.raises(ConfigError) as ei:
        await src.mark_done(external_id="42", external_url=None)
    assert "Completed state" in str(ei.value)
    assert fake.patched == []
