"""Monotonic ULID generator for agent-message primary keys.

26-char Crockford base32 ID: 48 bits of millisecond timestamp (big-endian)
+ 80 bits of randomness. **Strictly monotonic within this process**: when two
IDs are generated in the same millisecond, the second reuses the first's
random tail incremented by one (the standard ULID monotonicity scheme), so
``WHERE id > $cursor ORDER BY id ASC`` pagination can never skip a row that
was inserted after the cursor row. Without this property, same-millisecond
bursts sort by their random tails in arbitrary order and a cursor consumer
silently loses messages — the exact failure two flaky tests in
``tests/agents/test_messaging.py`` used to exhibit.

This intentionally duplicates neither the message-id scheme of
``core/ids.py`` (which uses the third-party ``python-ulid`` for item ids,
where same-millisecond ordering is irrelevant) nor that package's API:
messages need the monotonic guarantee, items don't, and the two id spaces
are unrelated.

Thread-safety: a module lock guards the (last_ts, last_rand) pair. The MCP
and web servers are single-threaded asyncio, but tests and future callers
may not be.
"""

from __future__ import annotations

import secrets
import threading
import time

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_RAND_BITS = 80
_RAND_MAX = (1 << _RAND_BITS) - 1

_lock = threading.Lock()
_last_ts_ms: int = -1
_last_rand: int = 0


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
    """Return a fresh 26-char ULID, strictly greater than any prior one.

    Same-millisecond calls increment the previous 80-bit random tail; a tail
    overflow (probability ~2^-80 per ms even under sustained bursts) bumps
    the timestamp component by one millisecond instead, preserving strict
    ordering at the cost of a 1 ms clock skew on the overflowing id.
    """
    global _last_ts_ms, _last_rand
    ts_ms = int(time.time() * 1000)
    with _lock:
        if ts_ms > _last_ts_ms:
            _last_ts_ms = ts_ms
            _last_rand = int.from_bytes(secrets.token_bytes(10), "big")
        elif _last_rand < _RAND_MAX:
            # Same millisecond (or clock went backwards): monotonic bump.
            _last_rand += 1
        else:
            _last_ts_ms += 1
            _last_rand = int.from_bytes(secrets.token_bytes(10), "big")
        return _encode(_last_ts_ms, 10) + _encode(_last_rand, 16)


__all__ = ["new_ulid"]
