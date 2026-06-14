"""Fernet symmetric encryption with PBKDF2-derived keys.

The salt is a project-static 16-byte constant: rotating it would invalidate
every stored ciphertext, so we hard-code it and document master-key rotation
as a v2 concern (re-encrypt-in-place).
"""

from __future__ import annotations

import base64

from cryptography.exceptions import InvalidSignature
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from notesmcp.credentials.errors import CredentialsLockedError

_SALT = b"\x6a\x9f\xd4\x12\x88\x3b\xe1\x07\xc4\x02\xae\x55\x73\x91\xdc\x18"
_ITERATIONS = 480_000


def derive_key(master_key: str) -> bytes:
    """PBKDF2-SHA256; returns a 44-char urlsafe-b64 Fernet key."""
    if not master_key:
        raise CredentialsLockedError("master_key is empty")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_SALT,
        iterations=_ITERATIONS,
    )
    return base64.urlsafe_b64encode(kdf.derive(master_key.encode("utf-8")))


def encrypt(plaintext: str, *, master_key: str) -> bytes:
    if not master_key:
        raise CredentialsLockedError("master_key is empty")
    return Fernet(derive_key(master_key)).encrypt(plaintext.encode("utf-8"))


def decrypt(ciphertext: bytes, *, master_key: str) -> str:
    if not master_key:
        raise CredentialsLockedError("master_key is empty")
    try:
        return Fernet(derive_key(master_key)).decrypt(ciphertext).decode("utf-8")
    except (InvalidToken, InvalidSignature) as e:
        raise CredentialsLockedError("ciphertext could not be decrypted") from e


__all__ = ["decrypt", "derive_key", "encrypt"]
