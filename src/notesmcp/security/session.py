"""Signed-cookie session for the /settings master-key gate.

No per-session store: the cookie carries (timestamp, hmac). Cookies and CSRF tokens are
signed with separate HKDF subkeys of the master key, never the key itself. Server restart
with a different NOTESMCP_MASTER_KEY invalidates every existing cookie,
which is the desired property. The signature also covers a session epoch kept
in the app settings table: signing out everywhere bumps it, which revokes every
cookie issued before. Epoch 0 signs the bare timestamp, so cookies from before
epochs existed stay valid until the first bump. Signing out one browser records a
digest of its cookie until the cookie would have expired anyway, so a copy of it
stops working too.
"""

from __future__ import annotations

import base64
import hmac
import secrets
import time
from functools import lru_cache
from hashlib import sha256

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

COOKIE_NAME = "notesmcp_session"
CSRF_FIELD = "csrf_token"
CSRF_HEADER = "x-csrf-token"
_DEFAULT_MAX_AGE = 24 * 3600
REMEMBER_MAX_AGE = 30 * 24 * 3600
_REMEMBER_MARK = b"r"
_NONCE_SEP = b"~"  # new cookies carry a random part after the timestamp; older ones have none
_CSRF_PREFIX = b"csrf:"


_SESSION_INFO = b"notesmcp/session-signing/v1"
_CSRF_INFO = b"notesmcp/csrf/v1"


@lru_cache(maxsize=8)
def _subkey(master_key: str, info: bytes) -> bytes:
    """HKDF-SHA256 subkey of the master key; each use gets its own ``info`` label."""
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info)
    return hkdf.derive(master_key.encode("utf-8"))


def _session_key(master_key: str) -> bytes:
    return _subkey(master_key, _SESSION_INFO)


def _csrf_key(master_key: str) -> bytes:
    return _subkey(master_key, _CSRF_INFO)


def _sign(payload: bytes, *, master_key: str) -> bytes:
    return hmac.new(_session_key(master_key), payload, sha256).digest()


def _signed_part(ts: bytes, epoch: int) -> bytes:
    return ts if epoch == 0 else str(epoch).encode("ascii") + b":" + ts


def _read_timestamp(ts_bytes: bytes) -> tuple[bool, int]:
    """(remembered, issued-at seconds) from the timestamp field, with or without a random part."""
    remembered = ts_bytes.startswith(_REMEMBER_MARK)
    body = ts_bytes[len(_REMEMBER_MARK) :] if remembered else ts_bytes
    return remembered, int(body.split(_NONCE_SEP, 1)[0].decode("ascii"))


def digest(cookie: str) -> str:
    """A short fingerprint of a cookie for the signed-out list (the cookie itself is not kept)."""
    return sha256(cookie.encode("ascii", "replace")).hexdigest()[:32]


def expires_at(cookie: str, *, max_age_secs: int = _DEFAULT_MAX_AGE) -> int | None:
    """When a cookie stops verifying on its own (Unix seconds), or None when it cannot be read."""
    try:
        raw = base64.urlsafe_b64decode(cookie.encode("ascii"))
        ts_bytes, _ = raw.split(b".", 1)
        remembered, ts = _read_timestamp(ts_bytes)
    except (ValueError, UnicodeDecodeError):
        return None
    return ts + (max(max_age_secs, REMEMBER_MAX_AGE) if remembered else max_age_secs)


def issue(*, master_key: str, epoch: int = 0, remember: bool = False) -> str:
    """A session token, unique per sign-in; "remember" is signed, so it cannot be edited in."""
    ts = str(int(time.time())).encode("ascii") + _NONCE_SEP + secrets.token_hex(6).encode("ascii")
    if remember:
        ts = _REMEMBER_MARK + ts
    sig = _sign(_signed_part(ts, epoch), master_key=master_key)
    return base64.urlsafe_b64encode(ts + b"." + sig).decode("ascii")


def csrf_token(cookie: str | None, *, master_key: str) -> str:
    """Derive a CSRF token bound to the caller's session cookie.

    Double-submit pattern: the token is ``HMAC(csrf_subkey, "csrf:" || cookie)``.
    A page rendered for a valid session embeds this token in a hidden field;
    the POST handler recomputes it from the presented cookie and compares. An
    attacker's cross-site form cannot read the victim's cookie, so it cannot
    produce a matching token even though the browser attaches the cookie.
    Returns "" when there is no session cookie to bind to; a cookie outside ASCII is never one
    this server issued.
    """
    if not cookie or not master_key or not cookie.isascii():
        return ""
    digest = hmac.new(_csrf_key(master_key), _CSRF_PREFIX + cookie.encode("ascii"), sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


def verify_csrf(token: str | None, cookie: str | None, *, master_key: str) -> bool:
    """Constant-time check that ``token`` matches the cookie-bound CSRF token."""
    expected = csrf_token(cookie, master_key=master_key)
    # compare_digest takes only ASCII text; a token outside it is simply not ours.
    if not expected or not token or not token.isascii():
        return False
    return hmac.compare_digest(token, expected)


def verify(
    cookie: str | None,
    *,
    master_key: str,
    epoch: int = 0,
    max_age_secs: int = _DEFAULT_MAX_AGE,
    signed_out: frozenset[str] = frozenset(),
) -> bool:
    """True for a cookie this master key signed in the current ``epoch`` within ``max_age_secs``.

    ``signed_out`` holds the digests of cookies whose browser signed out; those never verify again.
    """
    if not cookie or not master_key:
        return False
    if signed_out and digest(cookie) in signed_out:
        return False
    try:
        raw = base64.urlsafe_b64decode(cookie.encode("ascii"))
        ts_bytes, sig = raw.split(b".", 1)
        expected = _sign(_signed_part(ts_bytes, epoch), master_key=master_key)
        if not hmac.compare_digest(sig, expected):
            return False
        remembered, ts = _read_timestamp(ts_bytes)
    except (ValueError, UnicodeDecodeError):
        return False
    return (time.time() - ts) <= (
        max(max_age_secs, REMEMBER_MAX_AGE) if remembered else max_age_secs
    )


__all__ = [
    "COOKIE_NAME",
    "CSRF_FIELD",
    "CSRF_HEADER",
    "REMEMBER_MAX_AGE",
    "csrf_token",
    "digest",
    "expires_at",
    "issue",
    "verify",
    "verify_csrf",
]
