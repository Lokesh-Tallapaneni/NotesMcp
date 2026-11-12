"""TrustPolicy: the environment switches that decide who is trusted, read in one place."""

from __future__ import annotations

import itertools

import pytest

from notesmcp.security.trust import TrustPolicy, peer_may_forward

ENV = {
    "NOTESMCP_TRUST_PROXY_HEADERS": "trust_proxy_headers",
    "NOTESMCP_REQUIRE_AUTH": "require_auth",
    "NOTESMCP_ALLOW_UNAUTHENTICATED_API": "allow_unauthenticated",
}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*ENV, "NOTESMCP_TRUSTED_PROXIES"):
        monkeypatch.delenv(name, raising=False)


def test_the_default_policy_trusts_nothing_extra() -> None:
    assert TrustPolicy.from_env() == TrustPolicy()


@pytest.mark.parametrize("name", list(ENV))
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1", True),
        ("true", True),
        (" YES ", True),
        ("on", True),
        ("0", False),
        ("", False),
        ("nope", False),
    ],
)
def test_each_switch_reads_the_usual_truthy_spellings(
    monkeypatch: pytest.MonkeyPatch, name: str, raw: str, expected: bool
) -> None:
    monkeypatch.setenv(name, raw)
    assert getattr(TrustPolicy.from_env(), ENV[name]) is expected


def test_switches_are_independent(monkeypatch: pytest.MonkeyPatch) -> None:
    for combo in itertools.product([False, True], repeat=len(ENV)):
        for name, on in zip(ENV, combo, strict=True):
            monkeypatch.setenv(name, "1" if on else "0")
        policy = TrustPolicy.from_env()
        assert tuple(getattr(policy, attr) for attr in ENV.values()) == combo


def test_trusted_proxies_are_split_and_trimmed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", " 10.0.0.1 , 10.0.0.2,, ")
    assert TrustPolicy.from_env().trusted_proxies == frozenset({"10.0.0.1", "10.0.0.2"})


@pytest.mark.parametrize(
    ("flag", "proxies", "peer", "believed"),
    [
        (False, (), "127.0.0.1", False),  # no opt-in: never believe the header
        (True, (), "127.0.0.1", True),  # same-box proxy
        (True, (), "203.0.113.9", False),  # remote peer cannot speak for a client
        (False, ("10.0.0.1",), "10.0.0.1", True),  # declared proxy
        (False, ("10.0.0.1",), "127.0.0.1", False),  # a list replaces the loopback rule
        (True, ("10.0.0.1",), "127.0.0.1", False),
        (True, ("10.0.0.1",), "10.0.0.2", False),
    ],
)
def test_who_may_forward(flag: bool, proxies: tuple[str, ...], peer: str, believed: bool) -> None:
    policy = TrustPolicy(trust_proxy_headers=flag, trusted_proxies=frozenset(proxies))
    assert policy.may_forward(peer) is believed
    if not proxies:
        assert peer_may_forward(peer, flag_enabled=flag) is believed


def test_the_policy_is_read_fresh_each_time(monkeypatch: pytest.MonkeyPatch) -> None:
    assert TrustPolicy.from_env().require_auth is False
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    assert TrustPolicy.from_env().require_auth is True
