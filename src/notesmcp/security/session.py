"""Signed-cookie session for the /settings master-key gate.

No server-side store: the cookie carries (timestamp, hmac). Server restart
with a different NOTESMCP_MASTER_KEY invalidates every existing cookie,
which is the desired property.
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
_CSRF_PREFIX = b"csrf:"


def _sign(payload: bytes, *, master_key: str) -> bytes:
    return hmac.new(master_key.encode("utf-8"), payload, sha256).digest()


def issue(*, master_key: str) -> str:
    ts = str(int(time.time())).encode("ascii")
    sig = _sign(ts, master_key=master_key)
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


def verify(cookie: str | None, *, master_key: str, max_age_secs: int = _DEFAULT_MAX_AGE) -> bool:
    if not cookie or not master_key:
        return False
    try:
        raw = base64.urlsafe_b64decode(cookie.encode("ascii"))
        ts_bytes, sig = raw.split(b".", 1)
        expected = _sign(ts_bytes, master_key=master_key)
        if not hmac.compare_digest(sig, expected):
            return False
        ts = int(ts_bytes.decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return False
    return (time.time() - ts) <= max_age_secs


__all__ = [
    "COOKIE_NAME",
    "CSRF_FIELD",
    "CSRF_HEADER",
    "csrf_token",
    "issue",
    "verify",
    "verify_csrf",
]
