import pytest

from notesmcp.credentials.crypto import decrypt, derive_key, encrypt
from notesmcp.credentials.errors import CredentialsLockedError


def test_round_trip() -> None:
    ct = encrypt("hello", master_key="correct horse battery staple")
    assert decrypt(ct, master_key="correct horse battery staple") == "hello"


def test_wrong_key_fails() -> None:
    ct = encrypt("hello", master_key="a")
    with pytest.raises(CredentialsLockedError):
        decrypt(ct, master_key="b")


def test_empty_key_rejected() -> None:
    with pytest.raises(CredentialsLockedError):
        encrypt("hello", master_key="")
    with pytest.raises(CredentialsLockedError):
        decrypt(b"x", master_key="")


def test_derive_key_deterministic() -> None:
    a = derive_key("master")
    b = derive_key("master")
    assert a == b
    assert len(a) == 44  # urlsafe-b64 of 32 bytes


def test_ciphertext_is_bytes() -> None:
    ct = encrypt("hello", master_key="k")
    assert isinstance(ct, bytes)
