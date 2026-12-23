"""Behind a reverse proxy the server sees the browser's scheme and address, never the proxy's."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from veloce import TestClient

from notesmcp.entrypoint import build_server
from notesmcp.security import settings_auth
from notesmcp.security.api_key_middleware import rate_limit_key
from notesmcp.security.session import COOKIE_NAME, issue
from notesmcp.web.app import create_app
from tests._trust import app_with_switches, apply_switches
from tests.web.conftest import _build_aggregator

PASSPHRASE = "test-passphrase-behind-a-proxy"
# The in-process test client connects from the peer "testclient"; declaring it makes it the proxy.
PROXY = "testclient"
HTTPS = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "198.51.100.7"}


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "NOTESMCP_TRUSTED_PROXIES",
        "NOTESMCP_TRUST_PROXY_HEADERS",
        "NOTESMCP_REQUIRE_AUTH",
        "NOTESMCP_COOKIE_SECURE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    settings_auth._LOGIN_FAILURES.clear()


@pytest.fixture
def client() -> Iterator[TestClient]:
    svc = asyncio.run(_build_aggregator())
    yield TestClient(create_app(service=svc))


def _login_cookie(client: TestClient, headers: dict[str, str]) -> str:
    r = client.post(
        "/settings/login",
        data={"passphrase": PASSPHRASE, "next": "/"},
        headers=headers,
        follow_redirects=False,
    )
    assert r.status_code == 303
    return r.headers.get("set-cookie") or ""


# --- R1: uvicorn, the session cookie and HSTS ------------------------------------------------


def test_uvicorn_reads_forwarded_headers_only_from_declared_proxies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", "10.0.0.2, 10.0.0.1")
    cfg = build_server(app_with_switches(), host="127.0.0.1", port=0, service=None).config
    assert cfg.proxy_headers is True
    assert cfg.forwarded_allow_ips == ["10.0.0.1", "10.0.0.2"]


def test_the_same_box_flag_trusts_only_loopback_proxies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_TRUST_PROXY_HEADERS", "1")
    cfg = build_server(app_with_switches(), host="127.0.0.1", port=0, service=None).config
    assert cfg.proxy_headers is True
    assert cfg.forwarded_allow_ips == ["127.0.0.1", "::1"]


def test_without_a_declared_proxy_uvicorn_believes_no_forwarded_header() -> None:
    cfg = build_server(app_with_switches(), host="127.0.0.1", port=0, service=None).config
    assert cfg.proxy_headers is False


def test_the_cookie_is_secure_behind_a_trusted_https_proxy(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", PROXY)
    apply_switches(client.app)
    assert "secure" in _login_cookie(client, HTTPS).lower()


def test_a_forged_https_header_from_an_untrusted_peer_does_not_set_secure(
    client: TestClient,
) -> None:
    assert "secure" not in _login_cookie(client, HTTPS).lower()


@pytest.mark.parametrize(("mode", "headers", "secure"), [("on", {}, True), ("off", HTTPS, False)])
def test_cookie_secure_can_be_forced(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    headers: dict[str, str],
    secure: bool,
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", PROXY)
    monkeypatch.setenv("NOTESMCP_COOKIE_SECURE", mode)
    from notesmcp.config import Settings

    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc, settings=Settings()))
    assert ("secure" in _login_cookie(client, headers).lower()) is secure


def test_hsts_is_sent_over_https_through_a_trusted_proxy(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", PROXY)
    apply_switches(client.app)
    r = client.get("/healthz", headers=HTTPS)
    assert r.headers.get("strict-transport-security", "").startswith("max-age=")


@pytest.mark.parametrize("headers", [{}, HTTPS])
def test_hsts_is_not_sent_over_plain_http_or_a_forged_header(
    client: TestClient, headers: dict[str, str]
) -> None:
    assert "strict-transport-security" not in client.get("/healthz", headers=headers).headers


# --- R2: rate-limit buckets ---------------------------------------------------------------------


def _req(peer: str, headers: dict[str, str], cookies: dict[str, str] | None = None) -> object:
    return SimpleNamespace(
        state=SimpleNamespace(),
        client=SimpleNamespace(host=peer),
        headers=headers,
        cookies=cookies or {},
    )


async def test_visitors_behind_a_trusted_proxy_get_their_own_bucket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", "10.0.0.1")
    a = await rate_limit_key(_req("10.0.0.1", {"x-forwarded-for": "198.51.100.1"}))  # type: ignore[arg-type]
    b = await rate_limit_key(_req("10.0.0.1", {"x-forwarded-for": "198.51.100.2"}))  # type: ignore[arg-type]
    assert a == "ip:198.51.100.1" and b == "ip:198.51.100.2"


async def test_a_forwarded_header_from_an_undeclared_peer_names_no_bucket() -> None:
    key = await rate_limit_key(_req("203.0.113.9", {"x-forwarded-for": "198.51.100.1"}))  # type: ignore[arg-type]
    assert key == "ip:203.0.113.9"


async def test_a_signed_in_session_has_its_own_bucket_named_without_the_cookie() -> None:
    cookie = issue(master_key=PASSPHRASE)
    key = await rate_limit_key(_req("10.0.0.1", {}, {COOKIE_NAME: cookie}))  # type: ignore[arg-type]
    assert key is not None and key.startswith("session:")
    assert cookie not in key


async def test_a_forged_cookie_gets_no_session_bucket() -> None:
    key = await rate_limit_key(_req("10.0.0.1", {}, {COOKIE_NAME: "forged.value"}))  # type: ignore[arg-type]
    assert key == "ip:10.0.0.1"


def test_anonymous_traffic_through_the_proxy_does_not_lock_out_the_owner(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", PROXY)
    apply_switches(client.app)
    _login_cookie(client, {"X-Forwarded-For": "198.51.100.50"})
    cookie = client.cookies.get(COOKIE_NAME)
    client.cookies.clear()
    path = "/settings/logout"  # 30 per minute per client
    stranger = {"X-Forwarded-For": "203.0.113.66"}
    for _ in range(30):
        client.post(path, headers=stranger, follow_redirects=False)
    assert client.post(path, headers=stranger, follow_redirects=False).status_code == 429
    owner = client.post(
        path,
        headers={"X-Forwarded-For": "198.51.100.50", "Cookie": f"{COOKIE_NAME}={cookie}"},
        follow_redirects=False,
    )
    assert owner.status_code == 303


# --- R3: the sign-in backoff ------------------------------------------------------------------


def _bad_login(client: TestClient, xff: str | None) -> int:
    headers = {"X-Forwarded-For": xff} if xff else {}
    r = client.post(
        "/settings/login",
        data={"passphrase": "wrong", "next": "/"},
        headers=headers,
        follow_redirects=False,
    )
    return r.status_code


def test_a_visitor_behind_a_declared_proxy_is_backed_off_alone(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", PROXY)
    apply_switches(client.app)
    assert _bad_login(client, "203.0.113.5") == 401
    assert _bad_login(client, "203.0.113.5") == 429
    # Another visitor through the same proxy is not locked out by the first one.
    assert _bad_login(client, "198.51.100.9") == 401


def test_a_proxy_on_this_machine_is_not_treated_as_loopback(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUST_PROXY_HEADERS", "1")
    apply_switches(client.app)
    # The proxy sent no client address: the sender is still somebody else.
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", PROXY)
    apply_switches(client.app)
    assert _bad_login(client, None) == 401
    assert _bad_login(client, None) == 429


def test_the_phone_sign_in_backoff_is_the_usual_rate_limited_answer(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    # It answered its own "too_many_attempts" code, missing from the error table.
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", PROXY)
    apply_switches(client.app)
    assert _bad_login(client, "203.0.113.7") == 401
    r = client.post(
        "/settings/login/phone",
        json={"password": "wrong", "code": "000000"},
        headers={"X-Forwarded-For": "203.0.113.7"},
    )
    assert (r.status_code, r.json()["code"]) == (429, "rate_limited")
    assert r.json()["details"]["retry_after"] == int(r.headers["Retry-After"]) > 0


def test_a_direct_loopback_caller_is_never_backed_off(client: TestClient) -> None:
    for _ in range(3):
        assert _bad_login(client, None) == 401
