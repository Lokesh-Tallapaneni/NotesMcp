"""Session signing and CSRF use their own keys derived from the master key, not the key itself."""

from __future__ import annotations

import base64
import hmac
import time
from hashlib import sha256

from notesmcp.credentials.crypto import derive_key
from notesmcp.security import session

_MASTER = "correct horse battery staple"


def _signed_with_raw_master_key(ts: bytes) -> str:
    sig = hmac.new(_MASTER.encode("utf-8"), ts, sha256).digest()
    return base64.urlsafe_b64encode(ts + b"." + sig).decode("ascii")


def test_the_encryption_session_and_csrf_keys_all_differ() -> None:
    keys = {
        base64.urlsafe_b64decode(derive_key(_MASTER)),
        session._session_key(_MASTER),
        session._csrf_key(_MASTER),
        _MASTER.encode("utf-8"),
    }
    assert len(keys) == 4


def test_a_session_signed_with_the_master_key_itself_is_rejected() -> None:
    ts = f"{int(time.time())}~abcdef".encode("ascii")
    assert session.verify(_signed_with_raw_master_key(ts), master_key=_MASTER) is False


def test_a_csrf_token_made_with_the_master_key_itself_is_rejected() -> None:
    cookie = session.issue(master_key=_MASTER)
    old = hmac.new(_MASTER.encode("utf-8"), b"csrf:" + cookie.encode("ascii"), sha256).digest()
    token = base64.urlsafe_b64encode(old).decode("ascii")
    assert session.verify_csrf(token, cookie, master_key=_MASTER) is False


def test_sessions_and_csrf_tokens_issued_now_still_verify() -> None:
    cookie = session.issue(master_key=_MASTER)
    assert session.verify(cookie, master_key=_MASTER) is True
    token = session.csrf_token(cookie, master_key=_MASTER)
    assert session.verify_csrf(token, cookie, master_key=_MASTER) is True
