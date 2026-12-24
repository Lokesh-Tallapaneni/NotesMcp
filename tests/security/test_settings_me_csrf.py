"""PUT /api/v1/settings/me: a key may set the owner name; a browser session needs its CSRF token."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.security import api_key_middleware as akmw
from notesmcp.security import api_keys as ak
from notesmcp.security.session import COOKIE_NAME, csrf_token, verify_csrf
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

PASSPHRASE = "test-passphrase-for-owner-name"
ME = "/api/v1/settings/me"


@pytest.fixture
def remote(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, str]]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)
    svc = asyncio.run(_build_aggregator())
    minted = asyncio.run(ak.mint(svc.cache, label="phone", scope="write", kind="person"))
    yield TestClient(create_app(service=svc)), minted.token


def _session_cookie(client: TestClient) -> str:
    r = client.post(
        "/settings/login", data={"passphrase": PASSPHRASE, "next": "/"}, follow_redirects=False
    )
    assert r.status_code == 303
    cookie = str(client.cookies.get(COOKIE_NAME))
    client.cookies.clear()
    return cookie


def test_a_session_cookie_without_the_csrf_token_cannot_rename_the_owner(
    remote: tuple[TestClient, str],
) -> None:
    client, _ = remote
    cookie = _session_cookie(client)
    r = client.put(ME, json={"name": "Mallory"}, headers={"Cookie": f"{COOKIE_NAME}={cookie}"})
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"
    assert client.get(ME, headers={"Cookie": f"{COOKIE_NAME}={cookie}"}).json()["name"] != "Mallory"


def test_a_session_cookie_with_a_wrong_csrf_token_is_refused(
    remote: tuple[TestClient, str],
) -> None:
    client, _ = remote
    cookie = _session_cookie(client)
    r = client.put(
        ME,
        json={"name": "Mallory"},
        headers={"Cookie": f"{COOKIE_NAME}={cookie}", "x-csrf-token": "not-the-token"},
    )
    assert r.status_code == 403


def test_a_session_cookie_with_its_csrf_token_can_rename_the_owner(
    remote: tuple[TestClient, str],
) -> None:
    client, _ = remote
    cookie = _session_cookie(client)
    r = client.put(
        ME,
        json={"name": "Asha Rao"},
        headers={
            "Cookie": f"{COOKIE_NAME}={cookie}",
            "x-csrf-token": csrf_token(cookie, master_key=PASSPHRASE),
        },
    )
    assert r.status_code == 200 and r.json()["name"] == "Asha Rao"


def test_a_write_key_needs_no_csrf_token(remote: tuple[TestClient, str]) -> None:
    client, token = remote
    r = client.put(ME, json={"name": "Asha Rao"}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["name"] == "Asha Rao"


def test_a_request_with_neither_cookie_nor_key_is_refused(remote: tuple[TestClient, str]) -> None:
    client, _ = remote
    assert client.put(ME, json={"name": "Anon"}).status_code == 401


def test_reading_the_name_needs_no_csrf_token(remote: tuple[TestClient, str]) -> None:
    client, token = remote
    assert client.get(ME, headers={"Authorization": f"Bearer {token}"}).status_code == 200


PALETTE = "/api/v1/settings/appearance"


def test_the_palette_follows_the_same_rules_as_the_name(remote: tuple[TestClient, str]) -> None:
    client, token = remote
    cookie = _session_cookie(client)
    jar = {"Cookie": f"{COOKIE_NAME}={cookie}"}
    assert client.put(PALETTE, json={"palette": "paper"}, headers=jar).status_code == 403
    with_token = {**jar, "x-csrf-token": csrf_token(cookie, master_key=PASSPHRASE)}
    assert client.put(PALETTE, json={"palette": "paper"}, headers=with_token).status_code == 200
    bearer = {"Authorization": f"Bearer {token}"}
    assert client.put(PALETTE, json={"palette": "console"}, headers=bearer).status_code == 200
    assert client.put(PALETTE, json={"palette": "paper"}).status_code == 401


@pytest.mark.parametrize("token", ["\u00e9", "t\u00f6ken"])
def test_a_csrf_token_with_letters_outside_ascii_is_refused_not_a_crash(
    remote: tuple[TestClient, str], token: str
) -> None:
    client, _ = remote
    cookie = _session_cookie(client)
    r = client.put(
        ME,
        json={"name": "Mallory"},
        headers={"Cookie": f"{COOKIE_NAME}={cookie}", "x-csrf-token": token},
    )
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"


def test_a_session_cookie_outside_ascii_is_refused_not_a_crash(
    remote: tuple[TestClient, str],
) -> None:
    client, _ = remote
    r = client.put(
        ME,
        json={"name": "Mallory"},
        headers={"Cookie": f"{COOKIE_NAME}=\u00e9", "x-csrf-token": "x"},
    )
    assert r.status_code in (401, 403)


def test_no_csrf_token_is_derived_from_a_cookie_outside_ascii() -> None:
    assert csrf_token("\u00e9", master_key=PASSPHRASE) == ""
    assert verify_csrf("\u00e9", "cookie", master_key=PASSPHRASE) is False
