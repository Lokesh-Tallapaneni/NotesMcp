from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.security.session import COOKIE_NAME, verify
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator


def _client() -> TestClient:
    svc = asyncio.run(_build_aggregator())
    return TestClient(create_app(service=svc))


def test_login_get_renders() -> None:
    r = _client().get("/settings/login")
    assert r.status_code == 200
    assert "Sign in" in r.text


def test_login_get_carries_next_query_param() -> None:
    r = _client().get("/settings/login?next=/settings/security")
    assert r.status_code == 200
    assert "/settings/security" in r.text


def test_login_wrong_passphrase_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "right")
    r = _client().post(
        "/settings/login",
        data={"passphrase": "wrong"},
        follow_redirects=False,
    )
    assert r.status_code == 401
    assert "Invalid passphrase" in r.text


def test_login_empty_master_key_rejects(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    r = _client().post(
        "/settings/login",
        data={"passphrase": ""},
        follow_redirects=False,
    )
    assert r.status_code == 401


def test_login_correct_sets_cookie_and_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "right")
    r = _client().post(
        "/settings/login",
        data={"passphrase": "right", "next": "/settings"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers.get("location") == "/settings"
    cookie = r.cookies.get(COOKIE_NAME)
    assert cookie and verify(cookie, master_key="right")


def test_logout_clears_cookie() -> None:
    r = _client().post("/settings/logout", follow_redirects=False)
    assert r.status_code == 303
    set_cookie = r.headers.get("set-cookie") or ""
    assert COOKIE_NAME in set_cookie


# --- N-022: exponential backoff for non-loopback login attempts ------------


def test_login_backoff_math() -> None:
    from notesmcp.web.routes import settings as sroutes

    sroutes._LOGIN_FAILURES.clear()
    now = 100.0
    assert sroutes._login_retry_after("9.9.9.9", now) == 0.0
    sroutes._login_record_failure("9.9.9.9", now)
    assert 0 < sroutes._login_retry_after("9.9.9.9", now) <= 1.0
    sroutes._login_record_failure("9.9.9.9", now)
    assert sroutes._login_retry_after("9.9.9.9", now) == 2.0
    for _ in range(10):
        sroutes._login_record_failure("9.9.9.9", now)
    assert sroutes._login_retry_after("9.9.9.9", now) == sroutes._LOGIN_BACKOFF_CAP_SECS
    sroutes._login_clear("9.9.9.9")
    assert sroutes._login_retry_after("9.9.9.9", now) == 0.0


def test_login_loopback_never_throttled() -> None:
    from notesmcp.web.routes import settings as sroutes

    # Empty IP is deliberately NOT loopback — a client with no peer info
    # shouldn't get a blank check on the login backoff.
    for ip in ("127.0.0.1", "::1", "localhost", "testclient"):
        assert sroutes._login_is_loopback(ip)
    assert not sroutes._login_is_loopback("")
    assert not sroutes._login_is_loopback("203.0.113.7")
