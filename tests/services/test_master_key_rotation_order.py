"""A failed rotation must leave the key on disk able to decrypt every stored credential."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import CredentialsUnreadableError
from notesmcp.credentials import master_key as mk
from notesmcp.credentials.crypto import encrypt
from notesmcp.credentials.store import CredentialStore
from notesmcp.services.settings import rotate_master_key


@pytest.fixture
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "config"
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(directory))
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    mk.rotate_to(new_key="old-key", config_dir=directory)
    return directory


async def _store_with_secret(tmp_path: Path) -> tuple[UnifiedCache, CredentialStore]:
    cache = UnifiedCache(path=str(tmp_path / "creds.db"))
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key="old-key")
    await store.set("github", "token", "secret")
    return cache, store


async def _rotate(store: CredentialStore) -> None:
    await rotate_master_key(
        store, existing="old-key", current="old-key", new_key="new-key", confirm="new-key"
    )


async def _readable_with_key_on_disk(cache: UnifiedCache) -> bool:
    on_disk = mk.read_existing()
    assert on_disk is not None
    return await CredentialStore(cache=cache, master_key=on_disk).get("github", "token") == "secret"


async def test_a_failed_key_file_write_leaves_the_credentials_readable(
    tmp_path: Path, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, store = await _store_with_secret(tmp_path)

    def fail(path: Path, key: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(mk, "_write_file", fail)
    try:
        with pytest.raises(OSError, match="disk full"):
            await _rotate(store)
        assert await _readable_with_key_on_disk(cache)
    finally:
        await cache.close()


async def test_a_failed_final_swap_rolls_the_credentials_back(
    tmp_path: Path, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, store = await _store_with_secret(tmp_path)

    def fail(src: object, dst: object) -> None:
        raise OSError("cannot replace")

    monkeypatch.setattr(os, "replace", fail)
    try:
        with pytest.raises(OSError, match="cannot replace"):
            await _rotate(store)
        assert await _readable_with_key_on_disk(cache)
        assert await store.get("github", "token") == "secret"
        assert not (config_dir / "master.key.new").exists()
    finally:
        await cache.close()


async def test_a_failed_re_encryption_leaves_no_staged_key_behind(
    tmp_path: Path, config_dir: Path
) -> None:
    cache, store = await _store_with_secret(tmp_path)
    async with cache.connect() as conn:
        await conn.execute(
            "UPDATE credentials SET value_encrypted = ?",
            (encrypt("x", master_key="some-other-key"),),
        )
    try:
        with pytest.raises(CredentialsUnreadableError):
            await _rotate(store)
        assert mk.read_existing() == "old-key"
        assert not (config_dir / "master.key.new").exists()
    finally:
        await cache.close()


async def test_a_successful_rotation_replaces_the_key_file(
    tmp_path: Path, config_dir: Path
) -> None:
    cache, store = await _store_with_secret(tmp_path)
    try:
        await _rotate(store)
        assert mk.read_existing() == "new-key"
        assert not (config_dir / "master.key.new").exists()
        assert await _readable_with_key_on_disk(cache)
    finally:
        await cache.close()
