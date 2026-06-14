from __future__ import annotations

import pytest
from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.security.session import COOKIE_NAME, verify
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def _client() -> TestClient:
    return TestClient(create_app(service=ItemService(adapter=FakeAdapter())))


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
