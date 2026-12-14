from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import CredentialsLockedError
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    return cache


async def test_round_trip(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="k")
        await store.set("github", "token", "ghp_abc")
        assert await store.get("github", "token") == "ghp_abc"
    finally:
        await cache.close()


async def test_locked_when_no_master_key(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key=None)
        assert store.is_locked is True
        with pytest.raises(CredentialsLockedError):
            await store.set("github", "token", "x")
        with pytest.raises(CredentialsLockedError):
            await store.get("github", "token")
    finally:
        await cache.close()


async def test_a_locked_store_tells_which_key_reads_its_credentials(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key=None)
        assert await store.has_credentials() is False
        assert await store.any_readable_with("k") is False
        await CredentialStore(cache=cache, master_key="other").set("notion", "token", "x")
        await CredentialStore(cache=cache, master_key="k").set("github", "token", "y")
        assert await store.has_credentials() is True
        assert await store.any_readable_with("k") is True
        assert await store.any_readable_with("unknown") is False
    finally:
        await cache.close()


async def test_list_for(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="k")
        await store.set("github", "token", "t")
        await store.set("github", "login", "L")
        await store.set("notion", "token", "n")
        assert await store.list_for("github") == {"token": "t", "login": "L"}
        assert await store.list_for("notion") == {"token": "n"}
        assert await store.list_for("absent") == {}
    finally:
        await cache.close()


async def test_delete(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="k")
        await store.set("github", "token", "t")
        await store.delete("github", "token")
        assert await store.get("github", "token") is None
    finally:
        await cache.close()


async def test_upsert_overwrites(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="k")
        await store.set("github", "token", "first")
        await store.set("github", "token", "second")
        assert await store.get("github", "token") == "second"
    finally:
        await cache.close()
