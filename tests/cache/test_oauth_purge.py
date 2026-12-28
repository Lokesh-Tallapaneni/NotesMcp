"""The hourly clean-up of OAuth rows: what is just inside each limit stays, what is past it goes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.cache.oauth import StoredClient, StoredCode, StoredToken
from notesmcp.cache.unified import UnifiedCache
from notesmcp.security import api_keys as ak
from tests.databases import make_cache

NOW = datetime(2026, 12, 28, 12, tzinfo=UTC)
SECOND = timedelta(seconds=1)


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _client(cache: UnifiedCache, name: str, at: datetime) -> None:
    client = StoredClient(name, name, ("https://a.example/cb",), None, (), ())
    await cache.oauth.add_client(client, at=at)


async def _connection(cache: UnifiedCache, name: str, at: datetime) -> str:
    await _client(cache, name, at)
    key = await ak.mint(cache, label=name)
    await cache.oauth.add_connection(
        id=name, key_prefix=key.prefix, client_id=name, redirect_uri="u", resource="r", at=at
    )
    return key.prefix


async def _token(cache: UnifiedCache, name: str, *, access: datetime, refresh: datetime) -> None:
    token = StoredToken(f"a-{name}", f"r-{name}", name, name, name, ("read",), "r", access)
    await cache.oauth.add_token(token, refresh_expires_at=refresh)


async def _live(cache: UnifiedCache) -> set[str]:
    return {k.label for k in await ak.list_keys(cache) if k.revoked_at is None}


@pytest.mark.parametrize(("age", "kept"), [(-SECOND, True), (SECOND, False)])
async def test_a_registration_nobody_approved_goes_after_a_day(
    cache: UnifiedCache, age: timedelta, kept: bool
) -> None:
    await _client(cache, "c", NOW - timedelta(hours=24) - age)
    await cache.oauth.purge(NOW)
    assert (await cache.oauth.get_client("c") is not None) is kept


@pytest.mark.parametrize(("age", "kept"), [(-SECOND, True), (SECOND, False)])
async def test_an_approval_the_app_never_used_goes_after_ten_minutes(
    cache: UnifiedCache, age: timedelta, kept: bool
) -> None:
    prefix = await _connection(cache, "c", NOW - timedelta(minutes=10) - age)
    ended = await cache.oauth.purge(NOW)
    assert ended == ([] if kept else [prefix])
    assert (await _live(cache) == {"c"}) is kept


@pytest.mark.parametrize(("left", "kept"), [(SECOND, True), (-SECOND, False)])
async def test_a_connection_lasts_while_its_refresh_token_does(
    cache: UnifiedCache, left: timedelta, kept: bool
) -> None:
    await _connection(cache, "c", NOW - timedelta(days=90))
    await _token(cache, "c", access=NOW - timedelta(days=89), refresh=NOW + left)
    await cache.oauth.purge(NOW)
    assert (await cache.oauth.get_connection("c") is not None) is kept
    assert await cache.oauth.get_access_token("a-c") is None


async def test_expired_codes_and_the_tokens_of_an_ended_connection_go(cache: UnifiedCache) -> None:
    prefix = await _connection(cache, "c", NOW)
    await _token(cache, "c", access=NOW + SECOND, refresh=NOW + SECOND)
    for digest, left in (("old", -SECOND), ("new", SECOND)):
        code = StoredCode("c", "c", "https://a.example/cb", "x", ("read",), "r", NOW + left)
        await cache.oauth.add_code(digest, code)
    await cache.oauth.purge(NOW)
    assert await cache.oauth.take_code("old") is None
    assert await cache.oauth.take_code("new") is not None
    await ak.revoke(cache, prefix=prefix)
    await cache.oauth.purge(NOW)
    rows = await cache._db.fetch_all("SELECT digest FROM oauth_tokens")
    assert rows == []


async def test_a_bearer_key_is_never_touched(cache: UnifiedCache) -> None:
    await ak.mint(cache, label="mine")
    await cache.oauth.purge(NOW + timedelta(days=400))
    assert await _live(cache) == {"mine"}
