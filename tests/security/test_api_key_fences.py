"""A key fenced to projects and actions: stored, checked at mint, carried by verify."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.security import api_keys as ak
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    for pid, name in (("p1", "Acme"), ("p2", "Home")):
        await cache.upsert_project(id=pid, source="local", external_id=None, name=name)
    await cache.upsert_project(
        id="old", source="local", external_id=None, name="Old", archived=True
    )
    try:
        yield cache
    finally:
        await cache.close()


async def test_mint_with_projects_round_trips(cache: UnifiedCache) -> None:
    minted = await ak.mint(cache, label="bot", projects=[("p1", "write")])
    key = await ak.verify(cache, token=minted.token)
    assert key is not None
    assert key.projects == (("p1", "write"),)
    assert key.actions is None
    assert key.is_fenced


async def test_mint_with_actions_round_trips_sorted(cache: UnifiedCache) -> None:
    minted = await ak.mint(
        cache,
        label="bot",
        actions=["find_items", "add_item"],
        known_actions=frozenset({"find_items", "add_item"}),
    )
    key = await ak.verify(cache, token=minted.token)
    assert key is not None
    assert key.actions == ("add_item", "find_items")


@pytest.mark.parametrize(
    ("kind", "scope"), [("person", "write"), ("agent", "admin")], ids=["person", "admin"]
)
async def test_mint_refuses_fence_on_person_or_admin_key(
    cache: UnifiedCache, kind: str, scope: str
) -> None:
    with pytest.raises(ValidationError) as err:
        await ak.mint(cache, label="x", kind=kind, scope=scope, projects=[("p1", "read")])
    assert err.value.field == "projects"


async def test_mint_refuses_actions_on_person_key(cache: UnifiedCache) -> None:
    with pytest.raises(ValidationError) as err:
        await ak.mint(cache, label="x", kind="person", actions=["find_items"])
    assert err.value.field == "actions"


async def test_mint_refuses_access_above_scope(cache: UnifiedCache) -> None:
    with pytest.raises(ValidationError, match="read key cannot write"):
        await ak.mint(cache, label="x", scope="read", projects=[("p1", "write")])


@pytest.mark.parametrize("project_id", ["nope", "old"], ids=["unknown", "archived"])
async def test_mint_refuses_unknown_or_archived_project(
    cache: UnifiedCache, project_id: str
) -> None:
    with pytest.raises(ValidationError, match="no active project"):
        await ak.mint(cache, label="x", projects=[(project_id, "read")])


async def test_mint_refuses_bad_access_and_duplicates(cache: UnifiedCache) -> None:
    with pytest.raises(ValidationError, match="access must be"):
        await ak.mint(cache, label="x", projects=[("p1", "admin")])
    with pytest.raises(ValidationError, match="listed twice"):
        await ak.mint(cache, label="x", projects=[("p1", "read"), ("p1", "write")])


async def test_mint_refuses_unknown_action(cache: UnifiedCache) -> None:
    with pytest.raises(ValidationError, match="unknown action 'nope'"):
        await ak.mint(cache, label="x", actions=["nope"], known_actions=frozenset({"find_items"}))


async def test_unfenced_key_unchanged(cache: UnifiedCache) -> None:
    minted = await ak.mint(cache, label="plain")
    key = await ak.verify(cache, token=minted.token)
    assert key is not None
    assert key.projects == ()
    assert key.actions is None
    assert not key.is_fenced


async def test_key_whose_fence_rows_are_gone_is_refused(cache: UnifiedCache) -> None:
    minted = await ak.mint(cache, label="bot", projects=[("p1", "read")])
    async with cache.transaction() as conn:
        await conn.execute("DELETE FROM api_key_projects WHERE key_prefix = ?", (minted.prefix,))
    ak.clear_verify_cache(cache)
    assert await ak.verify(cache, token=minted.token) is None


async def test_a_key_replacing_one_whose_projects_are_gone_reaches_nothing(
    cache: UnifiedCache,
) -> None:
    old = await ak.mint(cache, label="bot", projects=[("p1", "read")])
    async with cache.transaction() as conn:
        await conn.execute("DELETE FROM api_key_projects WHERE key_prefix = ?", (old.prefix,))
    new = await ak.mint(cache, label="bot")
    assert await cache.add_missing_api_key_limits(new.prefix, old.prefix)
    assert await ak.verify(cache, token=new.token) is None


async def test_set_fence_takes_effect_on_next_verify(cache: UnifiedCache) -> None:
    minted = await ak.mint(cache, label="bot", projects=[("p1", "read")])
    assert await ak.verify(cache, token=minted.token) is not None  # now cached
    updated = await ak.set_fence(cache, minted.prefix, projects=[("p2", "write")], actions=None)
    assert updated.projects == (("p2", "write"),)
    key = await ak.verify(cache, token=minted.token)
    assert key is not None
    assert key.projects == (("p2", "write"),)


async def test_set_fence_on_revoked_key_is_not_found(cache: UnifiedCache) -> None:
    minted = await ak.mint(cache, label="bot")
    await ak.revoke(cache, prefix=minted.prefix)
    with pytest.raises(NotFoundError):
        await ak.set_fence(cache, minted.prefix, projects=[("p1", "read")], actions=None)


async def test_list_keys_carries_fences(cache: UnifiedCache) -> None:
    fenced = await ak.mint(cache, label="bot", projects=[("p1", "read"), ("p2", "write")])
    await ak.mint(cache, label="plain")
    by_prefix = {k.prefix: k for k in await ak.list_keys(cache)}
    assert by_prefix[fenced.prefix].projects == (("p1", "read"), ("p2", "write"))
    assert sum(1 for k in by_prefix.values() if not k.is_fenced) == 1


async def test_a_key_whose_projects_are_gone_has_an_empty_fence_not_none(
    cache: UnifiedCache,
) -> None:
    # None means "reads everything" to what hands an agent its automation runs and mentions.
    key = await ak.mint(cache, label="bot", projects=[("p1", "read")])
    async with cache.transaction() as conn:
        await conn.execute("DELETE FROM api_key_projects WHERE key_prefix = ?", (key.prefix,))
    fence = await ak.key_fence(cache, key.prefix)
    assert fence is not None
    assert not fence.can_read("p1") and not fence.can_read("p2")


async def test_an_unfenced_key_has_no_fence(cache: UnifiedCache) -> None:
    key = await ak.mint(cache, label="bot")
    assert await ak.key_fence(cache, key.prefix) is None
