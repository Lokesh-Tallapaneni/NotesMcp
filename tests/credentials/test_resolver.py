import os
from pathlib import Path
from unittest.mock import patch

from notesmcp.cache.unified import UnifiedCache
from notesmcp.credentials.resolver import resolve
from notesmcp.credentials.schema import CredentialField
from notesmcp.credentials.store import CredentialStore


async def _store(tmp_path: Path, master_key: str | None) -> tuple[CredentialStore, UnifiedCache]:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    return CredentialStore(cache=cache, master_key=master_key), cache


FIELD = CredentialField(key="token", env_var="X_TOKEN", label="X", kind="secret", required=True)


async def test_env_wins_over_store(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        await store.set("github", "token", "from_store")
        with patch.dict(os.environ, {"X_TOKEN": "from_env"}, clear=False):
            assert await resolve(FIELD, source="github", store=store) == "from_env"
    finally:
        await cache.close()


async def test_store_used_when_env_unset(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        await store.set("github", "token", "from_store")
        with patch.dict(os.environ, {}, clear=True):
            assert await resolve(FIELD, source="github", store=store) == "from_store"
    finally:
        await cache.close()


async def test_returns_none_when_neither(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        with patch.dict(os.environ, {}, clear=True):
            assert await resolve(FIELD, source="github", store=store) is None
    finally:
        await cache.close()


async def test_locked_store_falls_back_to_none(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, None)
    try:
        with patch.dict(os.environ, {}, clear=True):
            assert await resolve(FIELD, source="github", store=store) is None
    finally:
        await cache.close()


async def test_locked_store_does_not_block_env(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, None)
    try:
        with patch.dict(os.environ, {"X_TOKEN": "from_env"}, clear=False):
            assert await resolve(FIELD, source="github", store=store) == "from_env"
    finally:
        await cache.close()
