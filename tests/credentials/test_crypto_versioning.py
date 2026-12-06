import pytest
from cryptography.fernet import Fernet

from notesmcp.core.errors import CredentialsLockedError, CredentialsUnreadableError
from notesmcp.credentials.crypto import decrypt, derive_key, encrypt


def test_encrypt_prepends_version_byte() -> None:
    ct = encrypt("hello", master_key="k")
    assert ct[:1] == b"\x01"


def test_round_trip_with_version_byte() -> None:
    ct = encrypt("hello", master_key="k")
    assert decrypt(ct, master_key="k") == "hello"


def test_decrypt_accepts_legacy_unprefixed_fernet_token() -> None:
    legacy = Fernet(derive_key("k")).encrypt(b"legacy")
    assert decrypt(legacy, master_key="k") == "legacy"


def test_decrypt_rejects_unknown_version_byte() -> None:
    payload = b"\x99" + Fernet(derive_key("k")).encrypt(b"x")
    with pytest.raises(CredentialsUnreadableError, match="unknown ciphertext version byte"):
        decrypt(payload, master_key="k")


def test_decrypt_wrong_key_still_locked() -> None:
    ct = encrypt("hello", master_key="a")
    with pytest.raises(CredentialsLockedError):
        decrypt(ct, master_key="b")


async def test_a_row_in_an_unknown_format_reads_as_not_saved(tmp_path) -> None:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.credentials.store import CredentialStore

    cache = UnifiedCache(path=str(tmp_path / "c.db"))
    await cache.open()
    await cache.migrate()
    try:
        store = CredentialStore(cache=cache, master_key="k")
        await store.set("github", "token", "secret")
        await store.set("github", "owner", "me")
        async with cache.connect() as conn:
            await conn.execute(
                "UPDATE credentials SET value_encrypted=? WHERE key='token'", (b"\x99broken",)
            )
        assert await store.readable_for("github") == {"owner": "me"}
    finally:
        await cache.close()
