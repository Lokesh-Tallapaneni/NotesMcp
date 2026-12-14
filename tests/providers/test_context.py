"""The context a provider is built from carries its own store, settings and credentials only."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from notesmcp.aggregator.build import provider_context
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.providers.context import provider_logger
from notesmcp.sources.github.source import GitHubSource as Source
from tests.databases import make_cache

_T = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    try:
        yield c
    finally:
        await c.close()


async def test_the_context_is_built_for_one_provider(cache: UnifiedCache) -> None:
    settings = Settings(_env_file=None, timezone="Asia/Kolkata", github_request_timeout=4)  # type: ignore[call-arg]
    ctx = provider_context(
        "github",
        Source,
        cache=cache,
        settings=settings,
        creds={"token": "t"},
        clock=lambda: _T,
    )
    assert ctx.store.name == "github"
    assert ctx.settings.request_timeout == 4
    assert (ctx.cred("token"), ctx.cred("login")) == ("t", "")
    assert ctx.clock() == _T
    assert str(ctx.zone) == "Asia/Kolkata"
    assert ctx.logger.logger.name == Source.__module__
    with pytest.raises(TypeError):
        ctx.creds["token"] = "other"  # type: ignore[index]
    assert "'t'" not in repr(ctx)


def test_the_provider_logger_keeps_the_lines_own_fields(caplog: pytest.LogCaptureFixture) -> None:
    log = provider_logger("notesmcp.sources.acme.source", "acme")
    with caplog.at_level(logging.INFO, logger="notesmcp.sources.acme.source"):
        log.info("synced", extra={"count": 3})
    record = caplog.records[-1]
    assert (record.source, record.count) == ("acme", 3)  # type: ignore[attr-defined]
