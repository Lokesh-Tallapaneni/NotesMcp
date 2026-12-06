"""Fernet symmetric encryption with PBKDF2-derived keys.

The salt is a project-static 16-byte constant: rotating it would invalidate
every stored ciphertext, so we hard-code it and document master-key rotation
as a v2 concern (re-encrypt-in-place).

Ciphertext format: a one-byte version prefix followed by the Fernet token.
Version 0x01 is the current format. Tokens without a recognized prefix are
treated as legacy v0 (raw Fernet) for backward compatibility — Fernet tokens
always begin with the ASCII byte 'g' (0x67, the base64 encoding of Fernet's
own 0x80 version), so 0x01 cannot collide with a legacy token.
"""

from __future__ import annotations

import asyncio
import base64
from functools import lru_cache
from typing import Final

from cryptography.exceptions import InvalidSignature
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from notesmcp.core.errors import CredentialsLockedError, CredentialsUnreadableError

_SALT = b"\x6a\x9f\xd4\x12\x88\x3b\xe1\x07\xc4\x02\xae\x55\x73\x91\xdc\x18"
_ITERATIONS = 480_000
_KEY_VERSION: Final[bytes] = b"\x01"
_FERNET_LEGACY_PREFIX: Final[int] = 0x67


def derive_key(master_key: str) -> bytes:
    """PBKDF2-SHA256; returns a 44-char urlsafe-b64 Fernet key.

    Cached per master-key value: PBKDF2 at 480k iterations costs roughly 0.1-0.3 s
    of CPU, and every encrypt/decrypt previously re-derived it — a hot-loop
    tax on credential resolution (webhook secret lookups, source hot-reloads).
    The cache holds the derived key only for keys already present in process
    memory as plaintext, so it adds no new exposure; maxsize covers the
    active key plus a rotation in flight.
    """
    if not master_key:
        raise CredentialsLockedError("master_key is empty")
    return _derive_key_cached(master_key)


async def derive_key_off_loop(master_key: str) -> None:
    """Derive (and cache) the key in a worker thread so later encrypt/decrypt calls are cheap."""
    await asyncio.to_thread(derive_key, master_key)


@lru_cache(maxsize=4)
def _derive_key_cached(master_key: str) -> bytes:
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
    token = Fernet(derive_key(master_key)).encrypt(plaintext.encode("utf-8"))
    return _KEY_VERSION + token


def decrypt(ciphertext: bytes, *, master_key: str) -> str:
    if not master_key:
        raise CredentialsLockedError("master_key is empty")
    if not ciphertext:
        raise CredentialsLockedError("ciphertext is empty")
    first = ciphertext[0]
    if first == _KEY_VERSION[0]:
        payload = ciphertext[1:]
    elif first == _FERNET_LEGACY_PREFIX:
        payload = ciphertext
    else:
        raise CredentialsUnreadableError(f"unknown ciphertext version byte: 0x{first:02x}")
    try:
        return Fernet(derive_key(master_key)).decrypt(payload).decode("utf-8")
    except (InvalidToken, InvalidSignature) as e:
        raise CredentialsUnreadableError("ciphertext could not be decrypted") from e


__all__ = ["decrypt", "derive_key", "derive_key_off_loop", "encrypt"]
