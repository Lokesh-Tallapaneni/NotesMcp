"""Signed-cookie session for the /settings master-key gate.

No per-session store: the cookie carries (timestamp, hmac). Server restart
with a different NOTESMCP_MASTER_KEY invalidates every existing cookie,
which is the desired property. The signature also covers a session epoch kept
in the app settings table: signing out bumps it, which revokes every cookie
issued before. Epoch 0 signs the bare timestamp, so cookies from before epochs
existed stay valid until the first bump.
"""

from __future__ import annotations

import base64
import hmac
import time
from hashlib import sha256

COOKIE_NAME = "notesmcp_session"
CSRF_FIELD = "csrf_token"
CSRF_HEADER = "x-csrf-token"
_DEFAULT_MAX_AGE = 24 * 3600
REMEMBER_MAX_AGE = 30 * 24 * 3600
_REMEMBER_MARK = b"r"
_CSRF_PREFIX = b"csrf:"


def _sign(payload: bytes, *, master_key: str) -> bytes:
    return hmac.new(master_key.encode("utf-8"), payload, sha256).digest()


def _signed_part(ts: bytes, epoch: int) -> bytes:
    return ts if epoch == 0 else str(epoch).encode("ascii") + b":" + ts


def issue(*, master_key: str, epoch: int = 0, remember: bool = False) -> str:
    """A signed session token; ``remember`` is part of what is signed, so it cannot be edited in."""
    ts = str(int(time.time())).encode("ascii")
    if remember:
        ts = _REMEMBER_MARK + ts
    sig = _sign(_signed_part(ts, epoch), master_key=master_key)
    return base64.urlsafe_b64encode(ts + b"." + sig).decode("ascii")


def csrf_token(cookie: str | None, *, master_key: str) -> str:
    """Derive a CSRF token bound to the caller's session cookie.

    Double-submit pattern: the token is ``HMAC(master_key, "csrf:" || cookie)``.
    A page rendered for a valid session embeds this token in a hidden field;
    the POST handler recomputes it from the presented cookie and compares. An
    attacker's cross-site form cannot read the victim's cookie, so it cannot
    produce a matching token even though the browser attaches the cookie.
    Returns "" when there is no session cookie to bind to.
    """
    if not cookie or not master_key:
        return ""
    digest = _sign(_CSRF_PREFIX + cookie.encode("ascii"), master_key=master_key)
    return base64.urlsafe_b64encode(digest).decode("ascii")


def verify_csrf(token: str | None, cookie: str | None, *, master_key: str) -> bool:
    """Constant-time check that ``token`` matches the cookie-bound CSRF token."""
    expected = csrf_token(cookie, master_key=master_key)
    if not expected or not token:
        return False
    return hmac.compare_digest(token, expected)


def verify(
    cookie: str | None,
    *,
    master_key: str,
    epoch: int = 0,
    max_age_secs: int = _DEFAULT_MAX_AGE,
) -> bool:
    """True for a cookie this master key signed in the current ``epoch`` within ``max_age_secs``."""
    if not cookie or not master_key:
        return False
    try:
        raw = base64.urlsafe_b64decode(cookie.encode("ascii"))
        ts_bytes, sig = raw.split(b".", 1)
        expected = _sign(_signed_part(ts_bytes, epoch), master_key=master_key)
        if not hmac.compare_digest(sig, expected):
            return False
        remembered = ts_bytes.startswith(_REMEMBER_MARK)
        ts = int((ts_bytes[len(_REMEMBER_MARK) :] if remembered else ts_bytes).decode("ascii"))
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
    "issue",
    "verify",
    "verify_csrf",
]
