"""Tiny ULID generator.

26-char Crockford base32 ID composed of 48 bits of millisecond timestamp
(big-endian) + 80 bits of randomness. Monotonic-friendly: two IDs generated
in the same millisecond sort by their random tail, and IDs across milliseconds
sort by time. Good enough for `WHERE id > $cursor ORDER BY id ASC` cursors.

We don't depend on the third-party `python-ulid` package — the implementation
fits in ~25 lines and keeps the dependency footprint flat.
"""

from __future__ import annotations

import secrets
import time

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def _encode(value: int, length: int) -> str:
    if value < 0:
        raise ValueError("ulid: cannot encode negative integers")
    chars = ["0"] * length
    for i in range(length - 1, -1, -1):
        chars[i] = _CROCKFORD[value & 0x1F]
        value >>= 5
    if value != 0:
        raise ValueError("ulid: integer overflow during encode")
    return "".join(chars)


def new_ulid() -> str:
    """Return a fresh 26-char ULID.

    Uses the current epoch-millisecond clock; randomness comes from
    ``secrets.token_bytes`` so two calls in the same millisecond collide with
    probability ~2^-80.
    """
    ts_ms = int(time.time() * 1000)
    rand_int = int.from_bytes(secrets.token_bytes(10), "big")
    return _encode(ts_ms, 10) + _encode(rand_int, 16)


__all__ = ["new_ulid"]
