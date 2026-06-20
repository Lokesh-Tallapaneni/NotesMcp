import pytest
from cryptography.fernet import Fernet

from notesmcp.credentials.crypto import decrypt, derive_key, encrypt
from notesmcp.credentials.errors import CredentialsLockedError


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
    with pytest.raises(ValueError, match="unknown ciphertext version byte"):
        decrypt(payload, master_key="k")


def test_decrypt_wrong_key_still_locked() -> None:
    ct = encrypt("hello", master_key="a")
    with pytest.raises(CredentialsLockedError):
        decrypt(ct, master_key="b")
