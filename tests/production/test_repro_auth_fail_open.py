"""Reproductions for production-deployment-plan P1: authentication fails open behind a proxy.

A same-box reverse proxy makes every remote request look like loopback. The TestClient peer is
loopback, so adding X-Forwarded-For (what a proxy adds) models a remote caller.
"""

from __future__ import annotations

import pytest
from veloce import TestClient

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.security import api_keys as ak
from notesmcp.security.startup import check_bind_safety
from notesmcp.security.trust import TrustPolicy
from tests._trust import apply_switches
from tests.databases import make_cache

REMOTE = {"X-Forwarded-For": "203.0.113.9"}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "NOTESMCP_TRUST_PROXY_HEADERS",
        "NOTESMCP_TRUSTED_PROXIES",
        "NOTESMCP_REQUIRE_AUTH",
        "NOTESMCP_ALLOW_UNAUTHENTICATED_API",
    ):
        monkeypatch.delenv(name, raising=False)


def test_p1_proxied_request_without_trust_setting_is_not_treated_as_loopback(
    client: TestClient,
) -> None:
    r = client.get("/api/v1/sources", headers=REMOTE)
    assert r.status_code == 401, r.text


def test_p1_direct_loopback_still_works_without_a_token(client: TestClient) -> None:
    assert client.get("/api/v1/sources").status_code == 200


def test_p1_require_auth_mode_demands_a_token_even_from_loopback(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    apply_switches(client.app)
    r = client.get("/api/v1/sources")
    assert r.status_code == 401
    assert r.json()["code"] in {"no_api_keys", "missing_api_key"}


async def _mint(client: TestClient) -> str:
    cache = client.app.state.service.cache
    return (await ak.mint(cache, label="laptop")).token


def test_p1_require_auth_mode_accepts_a_valid_token(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    token = asyncio.run(_mint(client))
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    apply_switches(client.app)
    r = client.get("/api/v1/sources", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text


def test_p1_xff_is_ignored_unless_the_peer_is_a_configured_proxy(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Trust is limited to listed proxy peers: the in-process peer is not listed, so the
    # claimed client address cannot make a request look local.
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", "10.9.8.7")
    apply_switches(client.app)
    r = client.get("/api/v1/sources", headers={"X-Forwarded-For": "127.0.0.1"})
    assert r.status_code == 401


async def test_p1_startup_refuses_public_bind_without_keys() -> None:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(ConfigError, match="API key"):
            await check_bind_safety("0.0.0.0", cache, allow_unauthenticated=False)
        await check_bind_safety("127.0.0.1", cache, allow_unauthenticated=False)
        await ak.mint(cache, label="first")
        await check_bind_safety("0.0.0.0", cache, allow_unauthenticated=False)
    finally:
        await cache.close()


async def test_p1_startup_check_honours_the_documented_escape_hatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    try:
        monkeypatch.setenv("NOTESMCP_ALLOW_UNAUTHENTICATED_API", "1")
        allowed = Settings().allow_unauthenticated_api
        await check_bind_safety("0.0.0.0", cache, allow_unauthenticated=allowed)
    finally:
        await cache.close()


def test_p1_refusing_a_public_bind_exits_promptly_instead_of_hanging(tmp_path) -> None:
    """Found by running the Docker image: the refusal raised but the process never exited."""
    import os
    import subprocess
    import sys

    env = {
        **os.environ,
        "NOTESMCP_WEB_HOST": "0.0.0.0",
        "NOTESMCP_SQLITE_PATH": str(tmp_path / "notes.db"),
        "NOTESMCP_MASTER_KEY": "test-key",
        "NOTESMCP_SOURCES": "local",
    }
    env.pop("NOTESMCP_ALLOW_UNAUTHENTICATED_API", None)
    done = subprocess.run(
        [sys.executable, "-m", "notesmcp.entrypoint", "--web"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode != 0
    assert "refusing to listen" in done.stderr and "--mint-key" in done.stderr
    assert "Traceback" not in done.stderr


class _Peer:
    def __init__(self, host: str) -> None:
        self.host = host


def test_xff_is_ignored_when_the_socket_peer_is_remote_even_with_the_proxy_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Remote host connecting directly (no proxy) sends X-Forwarded-For: 127.0.0.1."""
    from notesmcp.security.api_key_middleware import is_loopback_peer

    policy = TrustPolicy(trust_proxy_headers=True)
    spoof = {"x-forwarded-for": "127.0.0.1"}
    assert is_loopback_peer(_Peer("203.0.113.9"), spoof, policy=policy) is False
    # positive: a same-box proxy (loopback peer) is believed, and sees a remote client
    assert is_loopback_peer(_Peer("127.0.0.1"), spoof, policy=policy) is True
    remote = {"x-forwarded-for": "198.51.100.4"}
    assert is_loopback_peer(_Peer("127.0.0.1"), remote, policy=policy) is False


@pytest.mark.parametrize("name", ["testclient", "localhost", "LOCALHOST", "testserver"])
def test_a_forwarded_host_name_is_never_loopback(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Only a loopback IP literal in X-Forwarded-For counts; names are text anyone can write."""
    from notesmcp.security.api_key_middleware import is_loopback_peer

    policy = TrustPolicy(trust_proxy_headers=True)
    assert is_loopback_peer(_Peer("127.0.0.1"), {"x-forwarded-for": name}, policy=policy) is False
    assert is_loopback_peer(_Peer("127.0.0.1"), {"x-forwarded-for": "::1"}, policy=policy) is True


def test_dashboard_allowlist_ignores_forwarded_for_from_a_remote_peer() -> None:
    from types import SimpleNamespace

    from notesmcp.security.middleware import client_ip

    def req(host: str, xff: str) -> SimpleNamespace:
        return SimpleNamespace(client=_Peer(host), headers={"x-forwarded-for": xff})

    assert client_ip(req("203.0.113.9", "10.0.0.5"), trust_proxy=True) == "203.0.113.9"
    assert client_ip(req("127.0.0.1", "10.0.0.5"), trust_proxy=True) == "10.0.0.5"
    assert client_ip(req("127.0.0.1", "10.0.0.5"), trust_proxy=False) == "127.0.0.1"
