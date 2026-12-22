"""C1 (design C01): a sign-in password separate from the master key."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.entrypoint import _clear_password
from notesmcp.security.session import COOKIE_NAME
from notesmcp.web.app import create_app
from tests.web.conftest import _TEST_PASSPHRASE, _attach_csrf, _build_aggregator

API = "/api/v1/settings/sign-in-password"
GOOD = "a-password-I-chose"


def _anonymous(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, object]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_aggregator())
    return TestClient(create_app(service=svc)), svc


def _sign_in(client: TestClient, secret: str) -> int:
    return client.post(
        "/settings/login", data={"passphrase": secret, "next": "/settings"}, follow_redirects=False
    ).status_code


def _signed_in(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, object]:
    client, svc = _anonymous(monkeypatch)
    assert _sign_in(client, _TEST_PASSPHRASE) == 303
    _attach_csrf(client, _TEST_PASSPHRASE)
    return client, svc


def test_s02_before_a_password_is_set_the_master_key_signs_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = _anonymous(monkeypatch)
    assert _sign_in(client, _TEST_PASSPHRASE) == 303


def test_s04_the_state_says_whether_a_password_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = _signed_in(monkeypatch)
    assert client.get(API).json() == {"set": False}
    assert client.put(API, json={"new_password": GOOD, "confirm": GOOD}).status_code == 200
    client2, _ = _anonymous(monkeypatch)
    assert client2.get(API).status_code == 401, "the state is only for a signed-in session"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"new_password": "short", "confirm": "short"}, "new_password"),
        ({"new_password": GOOD, "confirm": "something else"}, "confirm"),
        ({"new_password": _TEST_PASSPHRASE * 2, "confirm": _TEST_PASSPHRASE * 2}, None),
    ],
)
def test_s04_refusals_name_the_field(
    monkeypatch: pytest.MonkeyPatch, body: dict[str, str], field: str | None
) -> None:
    client, _ = _signed_in(monkeypatch)
    r = client.put(API, json=body)
    if field is None:  # long enough and different from the key: accepted
        assert r.status_code == 200
        return
    assert r.status_code == 422 and field in r.text
    assert client.get(API).json() == {"set": False}


def test_s04_a_password_equal_to_the_master_key_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "a-very-long-master-key-value")
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc))
    assert _sign_in(client, "a-very-long-master-key-value") == 303
    _attach_csrf(client, "a-very-long-master-key-value")
    r = client.put(
        API,
        json={
            "new_password": "a-very-long-master-key-value",
            "confirm": "a-very-long-master-key-value",
        },
    )
    assert r.status_code == 422 and "differ from the master key" in r.text


def test_s03_once_set_the_password_signs_in_and_the_master_key_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, svc = _signed_in(monkeypatch)
    assert client.put(API, json={"new_password": GOOD, "confirm": GOOD}).json() == {
        "ok": True,
        "relogin": True,
    }
    fresh = TestClient(create_app(service=svc))
    assert _sign_in(fresh, _TEST_PASSPHRASE) == 401
    refused = fresh.post("/settings/login", data={"passphrase": _TEST_PASSPHRASE})
    assert "Invalid password" in refused.text
    assert _sign_in(fresh, GOOD) == 303
    assert COOKIE_NAME in fresh.cookies


def test_s04_setting_a_password_signs_every_browser_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    app = create_app(service=asyncio.run(_build_aggregator()))
    client, other = TestClient(app), TestClient(app)  # two browsers of one running server
    assert _sign_in(client, _TEST_PASSPHRASE) == 303 and _sign_in(other, _TEST_PASSPHRASE) == 303
    _attach_csrf(client, _TEST_PASSPHRASE)
    assert other.get("/api/v1/settings/security").status_code == 200
    client.put(API, json={"new_password": GOOD, "confirm": GOOD})
    assert other.get("/api/v1/settings/security", follow_redirects=False).status_code == 401
    assert client.get("/api/v1/settings/security", follow_redirects=False).status_code == 401


def test_s05_changing_the_password_needs_the_current_one(monkeypatch: pytest.MonkeyPatch) -> None:
    client, svc = _signed_in(monkeypatch)
    client.put(API, json={"new_password": GOOD, "confirm": GOOD})
    again = TestClient(create_app(service=svc))
    assert _sign_in(again, GOOD) == 303
    _attach_csrf(again, _TEST_PASSPHRASE)
    wrong = again.put(
        API,
        json={"current": "not it", "new_password": "another-pass-1", "confirm": "another-pass-1"},
    )
    assert wrong.status_code == 422 and "current" in wrong.text
    ok = again.put(
        API, json={"current": GOOD, "new_password": "another-pass-1", "confirm": "another-pass-1"}
    )
    assert ok.status_code == 200
    third = TestClient(create_app(service=svc))
    assert _sign_in(third, GOOD) == 401 and _sign_in(third, "another-pass-1") == 303


def test_s06_reset_password_clears_it_and_the_master_key_signs_in_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, svc = _signed_in(monkeypatch)
    client.put(API, json={"new_password": GOOD, "confirm": GOOD})
    asyncio.run(_clear_password(svc.cache))
    fresh = TestClient(create_app(service=svc))
    assert _sign_in(fresh, GOOD) == 401
    assert _sign_in(fresh, _TEST_PASSPHRASE) == 303


def test_s07_the_login_page_says_which_secret_it_wants(monkeypatch: pytest.MonkeyPatch) -> None:
    client, svc = _signed_in(monkeypatch)
    before = TestClient(create_app(service=svc)).get("/settings/login").text
    assert "Master key" in before and "notesmcp --reset-password" not in before
    client.put(API, json={"new_password": GOOD, "confirm": GOOD})
    after = TestClient(create_app(service=svc)).get("/settings/login").text
    assert '<label class="meta" for="passphrase">Password</label>' in after
    assert "notesmcp --reset-password" in after and "Enter the master key" not in after
    assert _TEST_PASSPHRASE not in after and _TEST_PASSPHRASE not in before


def test_s07_the_key_file_path_is_not_shown_to_a_remote_visitor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", "127.0.0.1")
    client, _ = _anonymous(monkeypatch)
    page = client.get("/settings/login", headers={"X-Forwarded-For": "203.0.113.9"}).text
    assert "or the file" not in page


def test_the_throttled_login_page_asks_for_the_password_when_one_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.security import settings_auth
    from notesmcp.web.pages.settings import security

    client, svc = _signed_in(monkeypatch)
    assert client.put(API, json={"new_password": GOOD, "confirm": GOOD}).status_code == 200
    monkeypatch.setattr(security, "login_is_loopback", lambda _request: False)
    settings_auth._LOGIN_FAILURES.clear()
    anonymous = TestClient(create_app(service=svc))
    assert _sign_in(anonymous, "wrong one") == 401
    throttled = anonymous.post(
        "/settings/login", data={"passphrase": "wrong two", "next": "/"}, follow_redirects=False
    )
    assert throttled.status_code == 429
    assert "Too many attempts" in throttled.text
    assert "Master key" not in throttled.text
    assert "Password" in throttled.text
    settings_auth._LOGIN_FAILURES.clear()
