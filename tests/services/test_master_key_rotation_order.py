"""A failed or cancelled rotation leaves a key on disk that reads every stored credential."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import CredentialsUnreadableError
from notesmcp.credentials import master_key as mk
from notesmcp.credentials.crypto import encrypt
from notesmcp.credentials.rotation import reconcile_staged_rotation
from notesmcp.credentials.store import CredentialStore
from notesmcp.services import settings as settings_service
from notesmcp.services.settings import rotate_master_key
from tests.databases import make_cache


@pytest.fixture
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "config"
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(directory))
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    mk.stage_rotation(new_key="old-key", config_dir=directory)
    mk.commit_rotation(config_dir=directory)
    return directory


async def _store_with_secret(tmp_path: Path) -> tuple[UnifiedCache, CredentialStore]:
    cache = make_cache(str(tmp_path / "creds.db"))
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key="old-key")
    await store.set("github", "token", "secret")
    return cache, store


async def _rotate(store: CredentialStore) -> None:
    await rotate_master_key(
        store, existing="old-key", current="old-key", new_key="new-key", confirm="new-key"
    )


async def _readable_after_restart(tmp_path: Path) -> bool:
    """Open the database afresh with whatever key the next start would load."""
    cache = make_cache(str(tmp_path / "creds.db"))
    await cache.open()
    try:
        await reconcile_staged_rotation(CredentialStore(cache=cache, master_key=None))
        on_disk = mk.read_existing()
        assert on_disk is not None
        reader = CredentialStore(cache=cache, master_key=on_disk)
        return await reader.get("github", "token") == "secret"
    finally:
        await cache.close()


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
        assert mk.read_existing() == "old-key"
        assert await store.get("github", "token") == "secret"
    finally:
        await cache.close()
    assert await _readable_after_restart(tmp_path)


async def test_a_failed_swap_is_promoted_by_reconcile(
    tmp_path: Path, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, store = await _store_with_secret(tmp_path)

    def fail(*, config_dir: Path | None = None) -> Path:
        raise OSError("cannot replace")

    monkeypatch.setattr(settings_service, "commit_rotation", fail)
    try:
        with pytest.raises(OSError, match="cannot replace"):
            await _rotate(store)
        assert mk.read_existing() == "new-key"
        assert not (config_dir / "master.key.new").exists()
        assert await store.get("github", "token") == "secret"
    finally:
        await cache.close()
    assert await _readable_after_restart(tmp_path)


async def test_a_swap_that_keeps_failing_is_settled_at_the_next_start(
    tmp_path: Path, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, store = await _store_with_secret(tmp_path)

    real_replace = os.replace

    def fail(src: object, dst: object) -> None:
        # Only the swap onto master.key fails; writing the staged key still works.
        if Path(str(dst)).name == "master.key":
            raise OSError("cannot replace")
        real_replace(src, dst)  # type: ignore[arg-type]

    with monkeypatch.context() as patched:
        patched.setattr(os, "replace", fail)
        try:
            with pytest.raises(OSError, match="cannot replace"):
                await _rotate(store)
            assert (config_dir / "master.key.new").exists()
        finally:
            await cache.close()
    assert await _readable_after_restart(tmp_path)
    assert mk.read_existing() == "new-key"


async def test_cancelling_between_commit_and_swap_keeps_the_credentials_readable(
    tmp_path: Path, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, store = await _store_with_secret(tmp_path)
    committed = asyncio.Event()
    rotate_in_database = store.rotate_master_key

    async def commit_then_stall(*, new_key: str) -> int:
        rotated = await rotate_in_database(new_key=new_key)
        committed.set()
        await asyncio.sleep(60)
        return rotated

    monkeypatch.setattr(store, "rotate_master_key", commit_then_stall)
    task = asyncio.create_task(_rotate(store))
    try:
        await committed.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        await cache.close()
    assert await _readable_after_restart(tmp_path)
    assert mk.read_existing() == "new-key"


async def test_two_concurrent_rotations_leave_a_key_that_reads_the_credentials(
    tmp_path: Path, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, store = await _store_with_secret(tmp_path)
    first_staged, release_first = asyncio.Event(), asyncio.Event()
    rotate_in_database = store.rotate_master_key

    async def hold_the_first(*, new_key: str) -> int:
        if new_key == "key-a":
            first_staged.set()
            await release_first.wait()
        return await rotate_in_database(new_key=new_key)

    async def rotate_to(key: str) -> None:
        await rotate_master_key(
            store, existing="old-key", current="old-key", new_key=key, confirm=key
        )

    monkeypatch.setattr(store, "rotate_master_key", hold_the_first)
    first = asyncio.create_task(rotate_to("key-a"))
    try:
        await first_staged.wait()
        # The second rotation runs while the first sits between staging and re-encrypting.
        second = asyncio.create_task(rotate_to("key-b"))
        await asyncio.wait({second}, timeout=0.5)
        release_first.set()
        await asyncio.gather(first, second)
        assert mk.read_existing() == "key-b"
        assert not (config_dir / "master.key.new").exists()
    finally:
        await cache.close()
    assert await _readable_after_restart(tmp_path)


async def test_a_failed_re_encryption_keeps_the_old_key_live(
    tmp_path: Path, config_dir: Path
) -> None:
    cache, store = await _store_with_secret(tmp_path)
    await store.set("notion", "token", "other")
    async with cache.connect() as conn:
        await conn.execute(
            "UPDATE credentials SET value_encrypted = ? WHERE source = 'notion'",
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
    finally:
        await cache.close()
    assert await _readable_after_restart(tmp_path)
