"""Sign-in codes: after the password, a code from an authenticator app or a recovery code."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.entrypoint import _clear_password
from notesmcp.security import totp
from notesmcp.security.session import COOKIE_NAME
from notesmcp.security.two_step import PendingSignIns, turn_off_two_step
from notesmcp.services import two_step as two_step_service
from notesmcp.web.app import create_app
from tests.web.conftest import _TEST_PASSPHRASE, _attach_csrf, _build_aggregator

API = "/api/v1/settings/sign-in-codes"
PHONE = "/settings/login/phone"
PASSWORD = "a-password-I-chose"
_TOKEN = re.compile(r'name="token" value="([^"]+)"')


def _anonymous(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, Any]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_aggregator())
    return TestClient(create_app(service=svc)), svc


def _password_step(client: TestClient, secret: str = _TEST_PASSPHRASE) -> Any:
    return client.post(
        "/settings/login",
        data={"passphrase": secret, "next": "/settings"},
        follow_redirects=False,
    )


def _code_step(client: TestClient, token: str, code: str) -> Any:
    return client.post(
        "/settings/login",
        data={"step": "code", "token": token, "code": code},
        follow_redirects=False,
    )


def _code(secret: str, steps_ahead: int = 0) -> str:
    return totp.code_for(secret, totp.step_at(time.time()) + steps_ahead)


def _wrong(secret: str) -> str:
    """Six digits no code near now matches; a fixed guess is sometimes the real code."""
    now = totp.step_at(time.time())
    near = {totp.code_for(secret, now + step) for step in range(-3, 4)}
    return next(code for code in (str(n) * 6 for n in range(10)) if code not in near)


def _with_codes(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, Any, str, list[str]]:
    """A signed-in client on a server that asks for codes; the secret and recovery codes."""
    client, svc = _anonymous(monkeypatch)
    assert _password_step(client).status_code == 303
    _attach_csrf(client, _TEST_PASSPHRASE)
    setup = client.post(API, json={})
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    confirmed = client.put(API, json={"code": _code(secret)})
    assert confirmed.status_code == 200, confirmed.text
    return client, svc, secret, confirmed.json()["recovery_codes"]


def test_codes_start_only_once_a_code_from_the_app_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = _anonymous(monkeypatch)
    assert _password_step(client).status_code == 303
    _attach_csrf(client, _TEST_PASSPHRASE)
    assert client.get(API).json() == {"on": False, "recovery_left": 0}
    started = client.post(API, json={})
    assert started.status_code == 200, started.text
    setup = started.json()
    assert setup["uri"].startswith("otpauth://totp/") and setup["qr_svg"].startswith("<svg")
    assert client.put(API, json={"code": _wrong(setup["secret"])}).status_code == 422
    assert client.get(API).json()["on"] is False
    codes = client.put(API, json={"code": _code(setup["secret"])}).json()
    assert len(codes["recovery_codes"]) == 10 == len(set(codes["recovery_codes"]))
    assert client.get(API).json() == {"on": True, "recovery_left": 10}
    # A second app needs codes turned off first.
    assert client.post(API, json={}).status_code == 409


def test_with_codes_on_the_password_alone_does_not_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    _, svc, secret, _ = _with_codes(monkeypatch)
    browser = TestClient(create_app(service=svc))
    asked = _password_step(browser)
    assert asked.status_code == 200 and "Enter your code" in asked.text
    assert not browser.cookies.get(COOKIE_NAME)
    token = _TOKEN.search(asked.text).group(1)  # type: ignore[union-attr]
    assert _code_step(browser, token, _wrong(secret)).status_code == 401
    signed_in = _code_step(browser, token, _code(secret, 1))
    assert signed_in.status_code == 303 and browser.cookies.get(COOKIE_NAME)
    assert _code_step(browser, token, _code(secret, 1)).headers["location"].endswith("expired=1")


def test_a_code_signs_in_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _, svc, secret, _ = _with_codes(monkeypatch)
    first, second = TestClient(create_app(service=svc)), TestClient(create_app(service=svc))
    code = _code(secret, 1)
    one = _TOKEN.search(_password_step(first).text).group(1)  # type: ignore[union-attr]
    two = _TOKEN.search(_password_step(second).text).group(1)  # type: ignore[union-attr]
    assert _code_step(first, one, code).status_code == 303
    assert _code_step(second, two, code).status_code == 401


def test_a_recovery_code_signs_in_once(monkeypatch: pytest.MonkeyPatch) -> None:
    client, svc, _, recovery = _with_codes(monkeypatch)
    browser = TestClient(create_app(service=svc))
    token = _TOKEN.search(_password_step(browser).text).group(1)  # type: ignore[union-attr]
    assert _code_step(browser, token, recovery[0].upper()).status_code == 303
    again = TestClient(create_app(service=svc))
    token = _TOKEN.search(_password_step(again).text).group(1)  # type: ignore[union-attr]
    assert _code_step(again, token, recovery[0]).status_code == 401
    assert client.get(API).json() == {"on": True, "recovery_left": 9}


def test_five_wrong_codes_end_a_waiting_sign_in() -> None:
    waiting = PendingSignIns()
    token = waiting.add(remember=False, next_path="/", now=0.0, epoch=0)
    assert [waiting.failed(token) for _ in range(5)] == [True, True, True, True, False]
    assert waiting.get(token, 1.0) is None


def test_a_waiting_sign_in_ends_after_five_minutes() -> None:
    waiting = PendingSignIns()
    token = waiting.add(remember=True, next_path="/settings", now=0.0, epoch=0)
    assert waiting.get(token, 299.0) is not None
    assert waiting.get(token, 300.0) is None


def test_the_code_step_of_an_unknown_sign_in_starts_again(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = _anonymous(monkeypatch)
    answer = _code_step(client, "not-a-token", "123456")
    assert answer.status_code == 303 and answer.headers["location"].endswith("expired=1")


def test_turning_codes_off_needs_a_code(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, secret, _ = _with_codes(monkeypatch)
    assert client.request("DELETE", API, json={"code": _wrong(secret)}).status_code == 422
    assert client.get(API).json()["on"] is True
    assert client.request("DELETE", API, json={"code": _code(secret, 1)}).json()["on"] is False
    assert client.get(API).json() == {"on": False, "recovery_left": 0}


def test_reset_password_also_turns_codes_off(monkeypatch: pytest.MonkeyPatch) -> None:
    _, svc, _, _ = _with_codes(monkeypatch)
    asyncio.run(_clear_password(svc.cache))
    browser = TestClient(create_app(service=svc))
    assert _password_step(browser).status_code == 303


def _with_password(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, str]:
    client, svc, secret, _ = _with_codes(monkeypatch)
    assert (
        client.put(
            "/api/v1/settings/sign-in-password",
            json={"new_password": PASSWORD, "confirm": PASSWORD},
        ).status_code
        == 200
    )
    return svc, secret


def test_a_phone_signs_in_with_the_password_and_a_code(monkeypatch: pytest.MonkeyPatch) -> None:
    svc, secret = _with_password(monkeypatch)
    phone = TestClient(create_app(service=svc))
    answer = phone.post(PHONE, json={"password": PASSWORD, "code": _code(secret, 1), "admin": True})
    assert answer.status_code == 200 and answer.json()["scope"] == "admin"
    token = answer.json()["key"]
    keys = asyncio.run(svc.cache.list_api_keys())
    [key] = [k for k in keys if token.startswith(f"nmcp_{k['prefix']}")]
    assert key["scope"] == "admin" and key["kind"] == "person"
    assert key["label"] == "Phone (signed in with the password)"


@pytest.mark.parametrize("wrong", ["password", "code"])
def test_a_wrong_password_or_code_gets_the_same_answer(
    monkeypatch: pytest.MonkeyPatch, wrong: str
) -> None:
    svc, secret = _with_password(monkeypatch)
    body = {"password": PASSWORD, "code": _code(secret, 1)}
    body[wrong] = _wrong(secret) if wrong == "code" else "not-the-password"
    answer = TestClient(create_app(service=svc)).post(PHONE, json=body)
    assert answer.status_code == 401 and answer.json()["message"] == "Wrong password or code."


def test_a_wrong_password_still_checks_the_code_but_does_not_spend_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The code factor is verified even when the password is wrong, so the reply's timing cannot
    separate a wrong password from a wrong code; but a valid code is not used up by a password
    guess, so it still signs in afterwards."""
    svc, secret = _with_password(monkeypatch)
    code = _code(secret, 1)
    consumed: list[bool] = []
    real = two_step_service.check_sign_in_code

    async def spy(agg: Any, mk: Any, c: str, *, consume: bool = True) -> bool:
        consumed.append(consume)
        return await real(agg, mk, c, consume=consume)

    monkeypatch.setattr(two_step_service, "check_sign_in_code", spy)
    wrong_pw = TestClient(create_app(service=svc)).post(
        PHONE, json={"password": "not-the-password", "code": code}
    )
    assert wrong_pw.status_code == 401
    assert consumed == [False]  # the code was checked, but with consume off
    good = TestClient(create_app(service=svc)).post(
        PHONE, json={"password": PASSWORD, "code": code}
    )
    assert good.status_code == 200  # the valid code was not spent by the password guess


def test_a_phone_cannot_sign_in_with_a_password_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    client, svc = _anonymous(monkeypatch)
    assert _password_step(client).status_code == 303
    _attach_csrf(client, _TEST_PASSPHRASE)
    client.put(
        "/api/v1/settings/sign-in-password",
        json={"new_password": PASSWORD, "confirm": PASSWORD},
    )
    answer = TestClient(create_app(service=svc)).post(
        PHONE, json={"password": PASSWORD, "code": "123456"}
    )
    assert answer.status_code == 409 and answer.json()["code"] == "sign_in_codes_needed"


@pytest.mark.parametrize(
    "body",
    [
        {"password": 1, "code": "123456"},
        {"password": "x"},
        {"password": "x", "code": "1", "admin": "yes"},
    ],
)
def test_a_malformed_phone_sign_in_is_a_validation_error(
    monkeypatch: pytest.MonkeyPatch, body: Any
) -> None:
    client, _ = _anonymous(monkeypatch)
    r = client.post(PHONE, json=body)
    assert (r.status_code, r.json()["code"]) == (422, "validation")
    assert r.json()["details"]["field"] in {"password", "code", "admin"}


@pytest.mark.parametrize("how", ["sign out everywhere", "change the password"])
def test_ending_the_sign_ins_ends_the_phones_that_signed_in_with_the_password(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    from notesmcp.security import api_keys as ak
    from notesmcp.services.connect_phone import mint_phone_key

    client, svc, secret, recovery = _with_codes(monkeypatch)
    set_password = {"new_password": PASSWORD, "confirm": PASSWORD}
    assert client.put("/api/v1/settings/sign-in-password", json=set_password).status_code == 200
    phone = TestClient(create_app(service=svc))
    signed_in = phone.post(PHONE, json={"password": PASSWORD, "code": _code(secret, 1)}).json()
    paired = asyncio.run(mint_phone_key(svc)).token
    assert asyncio.run(ak.verify(svc.cache, token=signed_in["key"])) is not None
    # Setting the password signed this browser out; it signs in again with the password and a code.
    token = _TOKEN.search(_password_step(client, PASSWORD).text)
    assert token is not None
    assert _code_step(client, token.group(1), recovery[0]).status_code == 303
    _attach_csrf(client, _TEST_PASSPHRASE)
    if how == "sign out everywhere":
        ended = client.delete("/api/v1/settings/sessions", headers={"X-Requested-With": "NotesMCP"})
        assert ended.status_code == 204, ended.text
    else:
        changed = {
            "current": PASSWORD,
            "new_password": "another-one-I-chose",
            "confirm": "another-one-I-chose",
        }
        assert client.put("/api/v1/settings/sign-in-password", json=changed).status_code == 200
    ak.clear_verify_cache()
    assert asyncio.run(ak.verify(svc.cache, token=signed_in["key"])) is None
    assert asyncio.run(ak.verify(svc.cache, token=paired)) is not None  # paired on purpose: kept


def test_codes_turned_off_during_a_phone_sign_in_never_let_the_password_alone_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc, _ = _with_password(monkeypatch)
    keys_before = len(asyncio.run(svc.cache.list_api_keys()))
    real = two_step_service.is_two_step_on

    async def on_then_turned_off(agg: Any, master_key: str | None) -> bool:
        on = await real(agg, master_key)
        await turn_off_two_step(agg.cache)
        return on

    monkeypatch.setattr(two_step_service, "is_two_step_on", on_then_turned_off)
    answer = TestClient(create_app(service=svc)).post(
        PHONE, json={"password": PASSWORD, "code": "123456", "admin": True}
    )
    assert answer.status_code == 401
    assert len(asyncio.run(svc.cache.list_api_keys())) == keys_before


def test_a_password_change_ends_a_sign_in_waiting_for_its_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, secret, _ = _with_codes(monkeypatch)
    browser = TestClient(client.app)
    token = _TOKEN.search(_password_step(browser).text).group(1)  # type: ignore[union-attr]
    changed = client.put(
        "/api/v1/settings/sign-in-password",
        json={"new_password": PASSWORD, "confirm": PASSWORD},
    )
    assert changed.status_code == 200, changed.text
    answer = _code_step(browser, token, _code(secret, 1))
    assert answer.status_code == 303 and answer.headers["location"].endswith("expired=1")
    assert not browser.cookies.get(COOKIE_NAME)
