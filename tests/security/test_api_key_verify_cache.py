"""The verified-key cache belongs to one database and never outlives a revoke."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import aiosqlite
import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.security import api_keys as ak


async def _open() -> UnifiedCache:
    cache = UnifiedCache(path=":memory:")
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


class _RevokeDuringVerify:
    """Connection stand-in that revokes the key between verify's read and its cache fill."""

    def __init__(self, conn: aiosqlite.Connection, cache: UnifiedCache, prefix: str) -> None:
        self._conn = conn
        self._cache = cache
        self._prefix = prefix

    def execute(self, sql: str, params: Any = ()) -> Any:
        if sql.startswith("UPDATE api_keys SET last_used_at"):
            return self._revoke_then(sql, params)
        return self._conn.execute(sql, params)

    async def _revoke_then(self, sql: str, params: Any) -> Any:
        assert await ak.revoke(self._cache, prefix=self._prefix)
        return await self._conn.execute(sql, params)


async def test_a_verify_in_flight_cannot_refill_the_cache_after_a_revoke(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = await ak.mint(cache, label="soon revoked")
    real_transaction = cache.transaction

    @asynccontextmanager
    async def racing_transaction(**kwargs: Any) -> AsyncIterator[Any]:
        async with real_transaction(**kwargs) as conn:
            yield _RevokeDuringVerify(conn, cache, minted.prefix)

    monkeypatch.setattr(cache, "transaction", racing_transaction)
    await ak.verify(cache, token=minted.token)
    monkeypatch.undo()

    assert await ak.verify(cache, token=minted.token) is None
