"""Sign-in password hashing: scrypt from the standard library, parameters stored in the hash."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

MIN_LENGTH = 10
_N, _R, _P, _DKLEN, _SALT = 2**14, 8, 1, 32, 16
_PREFIX = "scrypt"


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def hash_password(password: str, *, n: int = _N, r: int = _R, p: int = _P) -> str:
    """``scrypt$n$r$p$salt$hash``; a fresh salt every time."""
    salt = secrets.token_bytes(_SALT)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=_DKLEN)
    return "$".join((_PREFIX, str(n), str(r), str(p), _b64(salt), _b64(digest)))


def verify_password(password: str, encoded: str | None) -> bool:
    """True when ``password`` matches ``encoded``; any malformed hash is a plain False."""
    if not encoded:
        return False
    try:
        prefix, n, r, p, salt, expected = encoded.split("$")
        if prefix != _PREFIX:
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=base64.b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(base64.b64decode(expected)),
        )
        return hmac.compare_digest(actual, base64.b64decode(expected))
    except (ValueError, TypeError):
        return False


__all__ = ["MIN_LENGTH", "hash_password", "verify_password"]
