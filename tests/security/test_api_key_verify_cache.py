"""The verified-key cache belongs to one database and never outlives a revoke."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.security import api_keys as ak
from tests.databases import make_cache


async def _open() -> UnifiedCache:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    return cache


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = await _open()
    yield c
    await c.close()


async def test_a_key_verified_on_one_database_does_not_work_on_another(
    cache: UnifiedCache,
) -> None:
    other = await _open()
    try:
        minted = await ak.mint(cache, label="here")
        assert await ak.verify(cache, token=minted.token) is not None
        assert await ak.verify(other, token=minted.token) is None
    finally:
        await other.close()


async def test_a_verify_in_flight_cannot_refill_the_cache_after_a_revoke(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = await ak.mint(cache, label="soon revoked")
    real_stamp = cache.stamp_api_key_used

    async def revoke_then_stamp(prefix: str, at: str) -> None:
        # The revoke lands between verify's read of the row and its cache fill.
        assert await ak.revoke(cache, prefix=minted.prefix)
        await real_stamp(prefix, at)

    monkeypatch.setattr(cache, "stamp_api_key_used", revoke_then_stamp)
    await ak.verify(cache, token=minted.token)
    monkeypatch.undo()

    assert await ak.verify(cache, token=minted.token) is None
