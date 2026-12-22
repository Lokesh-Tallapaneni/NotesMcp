"""Settings lists a key revoked long ago only when asked (PERF-151)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.services import api_keys as key_service
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _revoked(agg: AggregatorService, label: str, days_ago: int) -> None:
    minted = await ak.mint(agg.cache, label=label)
    at = (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()
    await agg.cache.mark_api_key_revoked(minted.prefix, at)


async def test_a_key_revoked_long_ago_is_listed_only_when_asked(agg: AggregatorService) -> None:
    await ak.mint(agg.cache, label="live")
    await _revoked(agg, "lately", days_ago=2)
    await _revoked(agg, "long ago", days_ago=key_service.REVOKED_KEYS_SHOWN_DAYS + 5)
    shown = [k.label for k in await key_service.list_keys(agg)]
    assert sorted(shown) == ["lately", "live"]
    every = [k.label for k in await key_service.list_keys(agg, include_revoked=True)]
    assert sorted(every) == ["lately", "live", "long ago"]
