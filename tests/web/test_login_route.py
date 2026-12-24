from __future__ import annotations

import asyncio
from typing import Any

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
    assert "Invalid master key" in r.text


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
    from notesmcp.security import settings_auth as sroutes

    sroutes._LOGIN_FAILURES.clear()
    now = 100.0
    assert sroutes.login_retry_after("9.9.9.9", now) == 0.0
    sroutes.record_login_failure("9.9.9.9", now)
    assert 0 < sroutes.login_retry_after("9.9.9.9", now) <= 1.0
    sroutes.record_login_failure("9.9.9.9", now)
    assert sroutes.login_retry_after("9.9.9.9", now) == 2.0
    for _ in range(10):
        sroutes.record_login_failure("9.9.9.9", now)
    assert sroutes.login_retry_after("9.9.9.9", now) == sroutes.LOGIN_BACKOFF_CAP_SECS
    sroutes.clear_login_failures("9.9.9.9")
    assert sroutes.login_retry_after("9.9.9.9", now) == 0.0


def test_login_loopback_never_throttled() -> None:
    from types import SimpleNamespace

    from notesmcp.security import settings_auth as sroutes

    def req(host: str | None) -> SimpleNamespace:
        client = SimpleNamespace(host=host) if host is not None else None
        return SimpleNamespace(client=client, headers={})

    # A caller with no peer info gets no blank check on the login backoff.
    for ip in ("127.0.0.1", "::1", "localhost", "testclient"):
        assert sroutes.login_is_loopback(req(ip))
    assert not sroutes.login_is_loopback(req(None))
    assert not sroutes.login_is_loopback(req("203.0.113.7"))


def test_the_login_page_uses_the_current_design_not_the_legacy_shell(client: TestClient) -> None:
    page = client.get("/settings/login").text
    assert 'class="brand-mark"' in page and 'for="passphrase"' in page
    assert "tb-brand" not in page and "airlock" not in page and "app.css" not in page


def test_a_wrong_passphrase_shows_an_alert_on_the_same_design(client: TestClient) -> None:
    r = client.post("/settings/login", data={"passphrase": "definitely-wrong", "next": "/settings"})
    assert r.status_code in {200, 401, 403}
    assert 'role="alert"' in r.text and "brand-mark" in r.text and "tb-brand" not in r.text


# --- A8: keep-signed-in, UI hint cookie, signed-out notice -------------------------------------


def _login(remember: bool, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "right")
    data = {"passphrase": "right", "next": "/settings"}
    if remember:
        data["remember"] = "1"
    return _client().post("/settings/login", data=data, follow_redirects=False)


def test_s05_login_defaults_to_24_hours_and_sets_the_ui_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = _login(False, monkeypatch)
    header = r.headers.get("set-cookie") or ""
    assert f"Max-Age={24 * 3600}" in header and "nm_signed_in=1" in header


def test_s05_keep_me_signed_in_sets_a_30_day_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _login(True, monkeypatch)
    header = r.headers.get("set-cookie") or ""
    assert f"Max-Age={30 * 24 * 3600}" in header
    cookie = r.cookies.get(COOKIE_NAME)
    assert cookie and verify(cookie, master_key="right")


def test_s06_login_page_offers_the_choice_and_the_signed_out_notice() -> None:
    page = _client().get("/settings/login?signed_out=1")
    assert 'name="remember"' in page.text and "You are signed out." in page.text
    assert "You are signed out." not in _client().get("/settings/login").text


def test_the_backoff_stays_at_its_cap_after_any_number_of_failures() -> None:
    """2 ** failures overflowed a float after about 1,025 failures, and every sign-in from that
    address then failed with a 500, the right passphrase included."""
    from notesmcp.security import settings_auth as sroutes

    sroutes._LOGIN_FAILURES.clear()
    for n in range(1100):
        sroutes.record_login_failure("9.9.9.9", float(n))
    wait = sroutes.login_retry_after("9.9.9.9", 1100.0)
    assert 0 < wait <= sroutes.LOGIN_BACKOFF_CAP_SECS
    sroutes._LOGIN_FAILURES.clear()
