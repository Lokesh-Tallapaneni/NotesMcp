"""A8 (design A08): keep-signed-in lives inside the signed token."""

from __future__ import annotations

import base64
import time

from notesmcp.security.session import REMEMBER_MAX_AGE, issue, verify

KEY = "test-passphrase-for-remember"
DAY = 24 * 3600


def test_s04_default_sessions_last_24_hours(monkeypatch) -> None:
    cookie = issue(master_key=KEY)
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + DAY - 60)
    assert verify(cookie, master_key=KEY)
    monkeypatch.setattr(time, "time", lambda: now + DAY + 60)
    assert not verify(cookie, master_key=KEY)


def test_s04_remembered_sessions_last_30_days_and_not_longer(monkeypatch) -> None:
    cookie = issue(master_key=KEY, remember=True)
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 29 * DAY)
    assert verify(cookie, master_key=KEY)
    monkeypatch.setattr(time, "time", lambda: now + REMEMBER_MAX_AGE + 60)
    assert not verify(cookie, master_key=KEY)


def test_s04_the_remember_flag_cannot_be_added_by_editing_the_cookie(monkeypatch) -> None:
    plain = issue(master_key=KEY)
    ts, sig = base64.urlsafe_b64decode(plain.encode()).split(b".", 1)
    forged = base64.urlsafe_b64encode(b"r" + ts + b"." + sig).decode()
    assert not verify(forged, master_key=KEY)
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 2 * DAY)
    assert not verify(plain, master_key=KEY), "the plain token is still limited to 24 h"


def test_a_remembered_session_also_dies_with_its_epoch() -> None:
    cookie = issue(master_key=KEY, epoch=2, remember=True)
    assert verify(cookie, master_key=KEY, epoch=2)
    assert not verify(cookie, master_key=KEY, epoch=3)
