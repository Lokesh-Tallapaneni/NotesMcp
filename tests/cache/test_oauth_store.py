"""OAuth storage: codes and refresh tokens work once, digests only, and a revoked key ends them."""

from __future__ import annotations

import asyncio
import hashlib
import pathlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from veloce.contrib.mcp.authorization import AccessToken, AuthorizationCode, OAuthClient

from notesmcp.cache.unified import UnifiedCache
from notesmcp.security import api_keys as ak
from notesmcp.security.oauth import DatabaseAuthorizationStore
from tests.databases import make_cache

RESOURCE = "https://n.example/mcp"
START = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def cache(tmp_path: pathlib.Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(cache: UnifiedCache, clock: Clock) -> DatabaseAuthorizationStore:
    return DatabaseAuthorizationStore(cache, resource=RESOURCE, clock=clock)


def _digest(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _client(client_id: str = "app") -> OAuthClient:
    return OAuthClient(
        client_id=client_id,
        redirect_uris=("https://claude.ai/cb",),
        client_name="Claude",
        scopes=frozenset({"read", "write"}),
    )


async def _connect(
    cache: UnifiedCache, store: DatabaseAuthorizationStore, client_id: str = "app"
) -> str:
    """A registered client with one connection; the connection's id is its key's prefix."""
    await store.save_client(_client(client_id))
    key = await ak.mint(cache, label="Claude")
    await cache.oauth.add_connection(
        id=f"c-{client_id}",
        key_prefix=key.prefix,
        client_id=client_id,
        redirect_uri="https://claude.ai/cb",
        resource=RESOURCE,
        at=START,
    )
    return key.prefix


def _code(resource: str | None = RESOURCE) -> AuthorizationCode:
    return AuthorizationCode(
        client_id="app",
        redirect_uri="https://claude.ai/cb",
        code_challenge="challenge",
        subject="c-app",
        scopes=frozenset({"read"}),
        resource=resource,
        expires_at=(START + timedelta(seconds=60)).timestamp(),
    )


def _token(refresh: str = "refresh", family: str = "f1") -> AccessToken:
    return AccessToken(
        client_id="app",
        subject="c-app",
        scopes=frozenset({"read", "write"}),
        resource=RESOURCE,
        expires_at=(START + timedelta(hours=1)).timestamp(),
        refresh_digest=_digest(refresh),
        family_id=family,
    )


async def test_client_reads_back_as_saved(store: DatabaseAuthorizationStore) -> None:
    await store.save_client(_client())
    assert await store.get_client("app") == _client()
    assert await store.get_client("other") is None


async def test_code_is_taken_once(cache: UnifiedCache, store: DatabaseAuthorizationStore) -> None:
    await _connect(cache, store)
    await store.save_code(_digest("code"), _code())
    taken = await asyncio.gather(*(store.take_code(_digest("code")) for _ in range(2)))
    assert [t for t in taken if t is not None] == [_code()]


async def test_missing_resource_is_filled_in(
    cache: UnifiedCache, store: DatabaseAuthorizationStore
) -> None:
    await _connect(cache, store)
    await store.save_code(_digest("code"), _code(resource=None))
    taken = await store.take_code(_digest("code"))
    assert taken is not None and taken.resource == RESOURCE


async def test_refresh_is_taken_once_and_its_family_is_known(
    cache: UnifiedCache, store: DatabaseAuthorizationStore
) -> None:
    await _connect(cache, store)
    await store.save_token(_digest("access"), _token())
    taken = await asyncio.gather(*(store.take_refresh(_digest("refresh")) for _ in range(2)))
    assert [t for t in taken if t is not None] == [(_digest("access"), _token())]
    assert await store.get_token(_digest("access")) is None
    assert await store.family_of_spent_refresh(_digest("refresh")) == "f1"
    assert await store.family_of_spent_refresh(_digest("never issued")) is None


async def test_revoking_a_family_ends_every_token_in_it(
    cache: UnifiedCache, store: DatabaseAuthorizationStore
) -> None:
    await _connect(cache, store)
    await store.save_token(_digest("access"), _token())
    await store.save_token(_digest("other"), _token(refresh="other-refresh", family="f2"))
    await store.revoke_family("f1")
    assert await store.get_token(_digest("access")) is None
    assert await store.take_refresh(_digest("refresh")) is None
    # The connection ends with it, so a pair issued while the reuse was found is dead too.
    await store.save_token(_digest("late"), _token(refresh="late-refresh"))
    for token in ("other", "late"):
        assert await store.get_token(_digest(token)) is None
        assert await store.take_refresh(_digest(f"{token}-refresh")) is None


async def test_a_refresh_token_for_another_address_is_refused(
    cache: UnifiedCache, store: DatabaseAuthorizationStore
) -> None:
    await _connect(cache, store)
    await store.save_token(_digest("access"), _token())
    moved = DatabaseAuthorizationStore(
        cache, resource="https://new.example/mcp", clock=lambda: START
    )
    assert await moved.take_refresh(_digest("refresh")) is None
    assert await moved.family_of_spent_refresh(_digest("refresh")) is None


async def test_deleting_an_expired_access_token_keeps_its_refresh(
    cache: UnifiedCache, store: DatabaseAuthorizationStore
) -> None:
    await _connect(cache, store)
    await store.save_token(_digest("access"), _token())
    await store.delete_token(_digest("access"))
    assert await store.get_token(_digest("access")) is None
    assert await store.take_refresh(_digest("refresh")) == (_digest("access"), _token())


@pytest.mark.parametrize(
    ("after", "works"),
    [(timedelta(days=89), True), (timedelta(days=90, seconds=1), False)],
)
async def test_refresh_stops_after_90_days(
    cache: UnifiedCache,
    store: DatabaseAuthorizationStore,
    clock: Clock,
    after: timedelta,
    works: bool,
) -> None:
    await _connect(cache, store)
    await store.save_token(_digest("access"), _token())
    clock.now = START + after
    assert (await store.take_refresh(_digest("refresh")) is not None) is works


async def test_revoked_key_ends_its_tokens(
    cache: UnifiedCache, store: DatabaseAuthorizationStore
) -> None:
    prefix = await _connect(cache, store)
    await store.save_token(_digest("access"), _token())
    await ak.revoke(cache, prefix=prefix)
    assert await store.get_token(_digest("access")) is None
    assert await store.take_refresh(_digest("refresh")) is None


async def test_unused_registrations_are_capped_at_200(
    cache: UnifiedCache, store: DatabaseAuthorizationStore, clock: Clock
) -> None:
    await _connect(cache, store, "connected")
    for n in range(201):
        clock.now = START + timedelta(seconds=n + 1)
        await store.save_client(_client(f"unused-{n}"))
    assert await store.get_client("connected") is not None
    assert await store.get_client("unused-0") is None
    assert await store.get_client("unused-1") is not None
    assert await store.get_client("unused-200") is not None


async def test_only_digests_are_stored(
    cache: UnifiedCache, store: DatabaseAuthorizationStore
) -> None:
    await _connect(cache, store)
    await store.save_code(_digest("raw-code"), _code())
    await store.save_token(_digest("raw-access"), _token(refresh="raw-refresh"))
    dumped = ""
    for table in ("oauth_clients", "oauth_connections", "oauth_codes", "oauth_tokens"):
        dumped += repr([tuple(r) for r in await cache._db.fetch_all(f"SELECT * FROM {table}")])
    assert _digest("raw-access") in dumped
    assert not any(raw in dumped for raw in ("raw-code", "raw-access", "raw-refresh"))
