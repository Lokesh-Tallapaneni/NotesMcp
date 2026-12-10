"""The public listener (internet mode): every caller is remote, whatever its address or headers."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.security import api_keys
from notesmcp.security.public_listener import mark_remote
from notesmcp.web.app import create_app
from tests.web.conftest import _TEST_PASSPHRASE, _build_aggregator

READ = "/api/v1/projects"
SPOOFS = [
    {},
    {"X-Forwarded-For": "127.0.0.1"},
    {"X-Real-IP": "127.0.0.1"},
    {"Forwarded": "for=127.0.0.1"},
    {"X-Forwarded-For": "203.0.113.9, 127.0.0.1"},
]


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NOTESMCP_TRUSTED_PROXIES", "NOTESMCP_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    # Even the same-box proxy flag must not make a public-listener caller local.
    monkeypatch.setenv("NOTESMCP_TRUST_PROXY_HEADERS", "1")
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)


@pytest.fixture
def app_and_svc() -> Iterator[tuple[Any, Any]]:
    svc = asyncio.run(_build_aggregator())
    app = create_app(service=svc)
    yield app, svc


def _clients(app: Any) -> tuple[TestClient, TestClient]:
    main = TestClient(app)
    return main, TestClient(mark_remote(app, scheme="https"))


@pytest.mark.parametrize("headers", SPOOFS)
def test_the_public_listener_never_counts_a_caller_as_local(
    app_and_svc: tuple[Any, Any], headers: dict[str, str]
) -> None:
    app, svc = app_and_svc
    _main, public = _clients(app)
    refused = public.get(READ, headers=headers)
    assert refused.status_code == 401 and refused.json()["code"] == "no_api_keys"
    token = asyncio.run(api_keys.mint(svc.cache, label="phone", scope="read", kind="person")).token
    assert public.get(READ, headers=headers).status_code == 401
    assert (
        public.get(READ, headers={**headers, "Authorization": "Bearer nope"}).json()["code"]
        == "invalid_api_key"
    )
    assert (
        public.get(READ, headers={**headers, "Authorization": f"Bearer {token}"}).status_code == 200
    )


def test_the_main_port_keeps_its_loopback_trust(app_and_svc: tuple[Any, Any]) -> None:
    app, _svc = app_and_svc
    main, _public = _clients(app)
    assert main.get(READ).status_code == 200


def test_the_setup_page_is_never_reachable_on_it(app_and_svc: tuple[Any, Any]) -> None:
    app, _svc = app_and_svc
    _main, public = _clients(app)
    token = str(app.state.setup_token)
    assert public.get(f"/setup?token={token}").status_code == 403
    assert (
        public.post(
            "/setup", data={"token": token, "password": "x" * 12, "confirm": "x" * 12}
        ).status_code
        == 403
    )


def test_it_keeps_the_callers_address_for_rate_limits_and_says_https() -> None:
    seen: list[tuple[Any, str, list[tuple[bytes, bytes]]]] = []

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        seen.append((scope["client"], scope["scheme"], scope["headers"]))

    scope = {
        "type": "http",
        "scheme": "http",
        "client": ("127.0.0.1", 50000),
        "headers": [
            (b"host", b"notes.example.com"),
            (b"x-forwarded-for", b"127.0.0.1, 203.0.113.9"),
            (b"x-forwarded-proto", b"http"),
            (b"x-real-ip", b"127.0.0.1"),
        ],
    }
    asyncio.run(mark_remote(app, scheme="https")(scope, None, None))
    client, scheme, headers = seen[0]
    assert client == ("203.0.113.9", 0) and scheme == "https"
    assert headers == [(b"host", b"notes.example.com")]
    scope["headers"] = [(b"x-forwarded-for", b"203.0.113.9, ::1")]
    asyncio.run(mark_remote(app, scheme="https")(scope, None, None))
    assert seen[1][0] == ("public-listener", 0), "a loopback address is never believed"


def test_lifespan_messages_pass_through_untouched() -> None:
    seen: list[dict[str, Any]] = []

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        seen.append(scope)

    scope = {"type": "lifespan"}
    asyncio.run(mark_remote(app, scheme="https")(scope, None, None))
    assert seen == [{"type": "lifespan"}]
