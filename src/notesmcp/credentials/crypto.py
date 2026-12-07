"""Fernet symmetric encryption with PBKDF2-derived keys.

Ciphertext formats, by their first byte:

- ``0x02``: a 16-byte salt, then the Fernet token; the key is PBKDF2-SHA256 at 600,000
  iterations (OWASP) over that salt. The store writes every row with one salt per install
  (``CredentialStore``), so the key is derived once, not once per row; the salt travels with
  the ciphertext so decrypting needs nothing else.
- ``0x01``: the Fernet token under a project-wide static salt at 480,000 iterations. Still read;
  rewritten as ``0x02`` when the master key is rotated.
- ``0x67`` (``g``): a bare Fernet token from before the version byte, read like ``0x01``.
"""

from __future__ import annotations

import asyncio
import base64
import secrets
from functools import lru_cache
from typing import Final

from cryptography.exceptions import InvalidSignature
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from notesmcp.core.errors import CredentialsLockedError, CredentialsUnreadableError

_LEGACY_SALT = b"\x6a\x9f\xd4\x12\x88\x3b\xe1\x07\xc4\x02\xae\x55\x73\x91\xdc\x18"
_LEGACY_ITERATIONS = 480_000
_ITERATIONS = 600_000
SALT_BYTES: Final = 16
_V1: Final[bytes] = b"\x01"
_V2: Final[bytes] = b"\x02"
_FERNET_LEGACY_PREFIX: Final[int] = 0x67


def new_salt() -> bytes:
    """A random per-install salt."""
    return secrets.token_bytes(SALT_BYTES)


def derive_key(master_key: str, salt: bytes | None = None) -> bytes:
    """PBKDF2-SHA256; a 44-char urlsafe-b64 Fernet key. ``salt`` None is the legacy v1 key.

    Cached per (key, salt): a derivation costs a few tenths of a second of CPU, and the cache
    holds only keys already present in process memory as plaintext.
    """
    if not master_key:
        raise CredentialsLockedError("master_key is empty")
    if salt is None:
        return _derive_key_cached(master_key, _LEGACY_SALT, _LEGACY_ITERATIONS)
    return _derive_key_cached(master_key, salt, _ITERATIONS)


async def derive_key_off_loop(master_key: str, salt: bytes | None = None) -> None:
    """Derive (and cache) the key in a worker thread so later encrypt/decrypt calls are cheap."""
    await asyncio.to_thread(derive_key, master_key, salt)


@lru_cache(maxsize=8)
def _derive_key_cached(master_key: str, salt: bytes, iterations: int) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    return base64.urlsafe_b64encode(kdf.derive(master_key.encode("utf-8")))


def encrypt(plaintext: str, *, master_key: str, salt: bytes | None = None) -> bytes:
    """A v2 ciphertext; without ``salt`` a fresh one is drawn (the store passes its own)."""
    if not master_key:
        raise CredentialsLockedError("master_key is empty")
    salt = new_salt() if salt is None else salt
    if len(salt) != SALT_BYTES:
        raise ValueError(f"salt must be {SALT_BYTES} bytes")
    token = Fernet(derive_key(master_key, salt)).encrypt(plaintext.encode("utf-8"))
    return _V2 + salt + token


def decrypt(ciphertext: bytes, *, master_key: str) -> str:
    if not master_key:
        raise CredentialsLockedError("master_key is empty")
    if not ciphertext:
        raise CredentialsLockedError("ciphertext is empty")
    first = ciphertext[0]
    salt: bytes | None = None
    if first == _V2[0] and len(ciphertext) > 1 + SALT_BYTES:
        salt, payload = ciphertext[1 : 1 + SALT_BYTES], ciphertext[1 + SALT_BYTES :]
    elif first == _V1[0]:
        payload = ciphertext[1:]
    elif first == _FERNET_LEGACY_PREFIX:
        payload = ciphertext
    else:
        raise CredentialsUnreadableError(f"unknown ciphertext version byte: 0x{first:02x}")
    try:
        return Fernet(derive_key(master_key, salt)).decrypt(payload).decode("utf-8")
    except (InvalidToken, InvalidSignature) as e:
        raise CredentialsUnreadableError("ciphertext could not be decrypted") from e


__all__ = ["SALT_BYTES", "decrypt", "derive_key", "derive_key_off_loop", "encrypt", "new_salt"]
