"""A source reports the rate-limit reset instant fixed when the header arrived, not re-derived."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.todoist.source import TodoistSource
from tests.databases import make_cache
from tests.providers._context import source_context

_RESET = datetime(2026, 1, 1, 12, 1, tzinfo=UTC)


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _azure(cache: UnifiedCache) -> Any:
    s = Settings()
    s.azure_org, s.azure_project, s.azure_token = "o", "p", SecretStr("t")
    return AzureSource(source_context(cache, "azure", s))


def _todoist(cache: UnifiedCache) -> Any:
    s = Settings()
    s.todoist_token = SecretStr("t")
    return TodoistSource(source_context(cache, "todoist", s))


@pytest.mark.parametrize("make", [_azure, _todoist])
async def test_status_reports_the_anchored_reset_time(cache: UnifiedCache, make: Any) -> None:
    src = make(cache)
    src._client._ratelimit_remaining = 0
    src._client._ratelimit_resets_at = "60"
    src._client._ratelimit_reset_wallclock = _RESET
    status = src.sync_state()
    assert status.ratelimit_resets_at == _RESET
