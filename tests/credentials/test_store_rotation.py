"""CredentialStore.rotate_master_key re-encrypts every row atomically."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import CredentialsLockedError, ValidationError
from notesmcp.credentials.crypto import decrypt
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    return cache


@pytest.mark.asyncio
async def test_rotation_re_encrypts_every_row(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="old-secret")
        await store.set("github", "token", "ghp_aaa")
        await store.set("github", "login", "octocat")
        await store.set("notion", "token", "secret_bbb")

        count = await store.rotate_master_key(new_key="new-secret")
        assert count == 3

        # Reads work with the new key
        assert await store.get("github", "token") == "ghp_aaa"
        assert await store.get("github", "login") == "octocat"
        assert await store.get("notion", "token") == "secret_bbb"

        # And ciphertext on disk cannot be decrypted with the old key
        async with (
            cache.connect() as conn,
            conn.execute(
                "SELECT value_encrypted FROM credentials WHERE source='notion' AND key='token'"
            ) as cur,
        ):
            row = await cur.fetchone()
        assert row is not None
        with pytest.raises(CredentialsLockedError):
            decrypt(row[0], master_key="old-secret")
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_rotation_rejects_empty_new_key(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="old-secret")
        with pytest.raises(ValidationError):
            await store.rotate_master_key(new_key="")
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_rotation_fails_when_store_locked(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key=None)
        with pytest.raises(CredentialsLockedError):
            await store.rotate_master_key(new_key="anything")
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_rotation_is_atomic_under_corrupt_row(tmp_path: Path) -> None:
    """If one row can't be decrypted (e.g. tampered ciphertext), the entire
    rotation aborts and leaves every row encrypted under the old key.

    The rotation orders rows by (source, key), so the github row is touched
    BEFORE the tampered notion row. Without rollback the github row would
    already be under the new key when notion's decrypt raises; the test
    asserts the github row is still readable with the OLD key, proving the
    transaction did roll back.
    """
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="old-secret")
        await store.set("github", "token", "ghp_xxx")
        # Tamper one row to look like it's encrypted with a different key.
        # "notion" sorts AFTER "github" so it is processed second; this is the
        # critical ordering that turns the assertion below into rollback proof.
        async with cache.connect() as conn:
            await conn.execute(
                "INSERT INTO credentials (source, key, value_encrypted, updated_at) "
                "VALUES (?, ?, ?, ?)",
                ("notion", "token", b"\x01garbage", "2026-01-01T00:00:00+00:00"),
            )
        with pytest.raises(CredentialsLockedError):
            await store.rotate_master_key(new_key="new-secret")
        # The valid row is still readable with the OLD key (rollback worked).
        assert await store.get("github", "token") == "ghp_xxx"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_concurrent_rotations_serialize_via_lock(tmp_path: Path) -> None:
    """Two concurrent rotate_master_key calls must serialise so neither sees
    a half-rotated state.

    Without the asyncio.Lock guarding rotate_master_key, caller B could read
    the row set after caller A's COMMIT and attempt to decrypt rows already
    re-encrypted under A's new key, raising CredentialsLockedError.
    """
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="k0")
        await store.set("github", "token", "ghp_xxx")
        await store.set("notion", "token", "secret_yyy")

        # Two rotations dispatched concurrently. The second call's `old` must
        # be the result of the first call's swap, so the second rotation must
        # itself be from k1 → k2 to succeed.
        import asyncio

        async def first() -> int:
            return await store.rotate_master_key(new_key="k1")

        async def second() -> int:
            return await store.rotate_master_key(new_key="k2")

        results = await asyncio.gather(first(), second(), return_exceptions=True)
        # Both rotations completed without exceptions.
        assert all(isinstance(r, int) for r in results), f"got: {results}"
        # Final state is reachable with the last-written key.
        assert await store.get("github", "token") == "ghp_xxx"
        assert await store.get("notion", "token") == "secret_yyy"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_a_credential_saved_during_a_rotation_stays_readable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A save that encrypted under the old key must not land after the rotation commits."""
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="old-secret")
        await store.set("github", "token", "ghp_aaa")
        writing, release = asyncio.Event(), asyncio.Event()
        real = cache.set_credential

        async def held_write(source: str, key: str, ciphertext: str) -> None:
            writing.set()
            await release.wait()
            await real(source, key, ciphertext)

        monkeypatch.setattr(cache, "set_credential", held_write)
        saving = asyncio.create_task(store.set("notion", "token", "secret_bbb"))
        await writing.wait()
        # The save is released the moment the rotation asks for the writer (past its key
        # derivation): a save not holding the writer then has to wait for the rotation's commit
        # and writes its old-key row after it; one holding it makes the rotation wait.
        entering = asyncio.Event()
        real_transaction = cache.transaction

        def watched_transaction() -> Any:
            entering.set()
            return real_transaction()

        monkeypatch.setattr(cache, "transaction", watched_transaction)
        rotating = asyncio.create_task(store.rotate_master_key(new_key="new-secret"))
        await asyncio.wait_for(entering.wait(), timeout=30)  # a failure bound only
        release.set()
        await asyncio.gather(saving, rotating)
        # Read as after a restart: a store that never knew the old key.
        restarted = CredentialStore(cache=cache, master_key="new-secret")
        assert await restarted.get("notion", "token") == "secret_bbb"
        assert await restarted.get("github", "token") == "ghp_aaa"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_a_reader_during_a_rotation_still_reads_the_rows_it_sees(tmp_path: Path) -> None:
    """The new key is in use before the rotation commits, so another connection may still read
    a row under the old key then: it must decrypt, not fail a webhook signature as unreadable."""
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="old-secret")
        await store.set("github", "token", "ghp_aaa")
        before = await cache.get_credential("github", "token")
        await store.rotate_master_key(new_key="new-secret")
        # A row as a reader saw it in the window: still the old ciphertext.
        await cache.set_credential("github", "token", before)
        assert await store.get("github", "token") == "ghp_aaa"
        assert await store.list_for("github") == {"token": "ghp_aaa"}
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_a_read_that_began_under_a_rotation_that_failed_still_reads(tmp_path: Path) -> None:
    """A reader took the new key, the rotation then failed at commit and put the old key back:
    the old row it reads must still decrypt."""
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="old-secret")
        await store.set("github", "token", "ghp_aaa")
        row = await cache.get_credential("github", "token")
        assert row is not None
        # As the reader holds it: the proposed key, read before the failed commit restored
        # "old-secret" and left no earlier key to fall back to.
        assert await store._decrypt(row, "proposed-new-secret") == "ghp_aaa"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_a_slow_read_across_two_rotations_still_reads(tmp_path: Path) -> None:
    """A read that saw the original row while two rotations went by keeps a key for it."""
    cache = await _open(tmp_path)
    try:
        store = CredentialStore(cache=cache, master_key="first-secret")
        await store.set("github", "token", "ghp_aaa")
        original = await cache.get_credential("github", "token")
        await store.rotate_master_key(new_key="second-secret")
        await store.rotate_master_key(new_key="third-secret")
        await cache.set_credential("github", "token", original)  # as the slow read saw it
        assert await store.get("github", "token") == "ghp_aaa"
    finally:
        await cache.close()
