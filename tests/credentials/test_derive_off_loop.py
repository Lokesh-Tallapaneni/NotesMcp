"""Deriving the Fernet key (PBKDF2, a fraction of a second) never stalls the event loop."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import time
from collections.abc import AsyncIterator, Awaitable
from functools import lru_cache

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.credentials import crypto
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache

_SLOW_SECS = 0.3


@lru_cache(maxsize=8)
def _slow_derive(master_key: str, salt: bytes, iterations: int) -> bytes:
    time.sleep(_SLOW_SECS)
    digest = hashlib.sha256(master_key.encode() + salt + str(iterations).encode()).digest()
    return base64.urlsafe_b64encode(digest)


@pytest.fixture
async def cache(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[UnifiedCache]:
    _slow_derive.cache_clear()
    monkeypatch.setattr(crypto, "_derive_key_cached", _slow_derive)
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _ticks_during(call: Awaitable[object]) -> int:
    ticks = 0
    stop = asyncio.Event()

    async def ticker() -> None:
        nonlocal ticks
        while not stop.is_set():
            await asyncio.sleep(0.01)
            ticks += 1

    task = asyncio.create_task(ticker())
    await asyncio.sleep(0)
    try:
        await call
    finally:
        stop.set()
        await task
    return ticks


async def test_the_first_use_derives_the_key_off_the_loop(cache: UnifiedCache) -> None:
    store = CredentialStore(cache=cache, master_key="first-key")
    assert await _ticks_during(store.set("s", "k", "secret")) >= 10
    assert await store.get("s", "k") == "secret"


async def test_rotation_derives_the_new_key_off_the_loop(cache: UnifiedCache) -> None:
    store = CredentialStore(cache=cache, master_key="old-key")
    await store.set("s", "k", "secret")
    assert await _ticks_during(store.rotate_master_key(new_key="new-key")) >= 10
    assert await store.get("s", "k") == "secret"


async def test_trying_a_key_against_stored_credentials_derives_off_the_loop(
    cache: UnifiedCache,
) -> None:
    store = CredentialStore(cache=cache, master_key="stored-key")
    await store.set("s", "k", "secret")
    assert await _ticks_during(store.any_readable_with("another-key")) >= 10
