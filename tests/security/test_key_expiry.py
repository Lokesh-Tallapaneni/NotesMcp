"""An expired key stops working but still keeps the gate closed."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.security import api_keys as ak
from tests.databases import make_cache


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    ak.clear_verify_cache()
    yield c
    await c.close()


async def _expire(cache: UnifiedCache) -> None:
    async with cache.connect() as conn:
        past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        await conn.execute("UPDATE api_keys SET expires_at = ?", (past,))
    ak.clear_verify_cache()


async def test_a_key_cannot_be_minted_already_expired(cache: UnifiedCache) -> None:
    with pytest.raises(ValidationError, match="future"):
        await ak.mint(cache, label="old", expires_at=datetime.now(UTC) - timedelta(seconds=1))


async def test_a_live_key_verifies(cache: UnifiedCache) -> None:
    key = await ak.mint(cache, label="live", expires_at=datetime.now(UTC) + timedelta(days=1))
    assert await ak.verify(cache, token=key.token) is not None


async def test_an_expired_key_no_longer_verifies(cache: UnifiedCache) -> None:
    key = await ak.mint(cache, label="old", expires_at=datetime.now(UTC) + timedelta(days=1))
    await _expire(cache)
    assert await ak.verify(cache, token=key.token) is None


async def test_a_deployment_with_only_an_expired_key_still_has_a_key(cache: UnifiedCache) -> None:
    await ak.mint(cache, label="old", expires_at=datetime.now(UTC) + timedelta(days=1))
    await _expire(cache)
    assert await ak.has_any_active_key(cache) is True


async def test_a_deployment_with_no_keys_has_none(cache: UnifiedCache) -> None:
    assert await ak.has_any_active_key(cache) is False
