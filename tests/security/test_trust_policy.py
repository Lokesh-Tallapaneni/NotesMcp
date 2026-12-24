"""TrustPolicy: the switches that decide who is trusted, built once from Settings."""

from __future__ import annotations

import itertools

import pytest

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.security.trust import TrustPolicy

ENV = {
    "NOTESMCP_TRUST_PROXY_HEADERS": "trust_proxy_headers",
    "NOTESMCP_REQUIRE_AUTH": "require_auth",
    "NOTESMCP_ALLOW_UNAUTHENTICATED_API": "allow_unauthenticated",
    "NOTESMCP_DISABLE_GATING": "gating_disabled",
}


def _policy() -> TrustPolicy:
    return TrustPolicy.from_settings(Settings())


def test_the_default_policy_trusts_nothing_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_ALLOWED_HOSTS")  # the test client's, set for the session
    assert _policy() == TrustPolicy()


@pytest.mark.parametrize("name", list(ENV))
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1", True),
        ("true", True),
        ("YES", True),
        (" yes ", True),  # stray spaces from an env file
        ("on", True),
        ("0", False),
        ("off", False),
        ("", False),  # NOTESMCP_REQUIRE_AUTH= in a compose template
    ],
)
def test_each_switch_reads_the_usual_spellings(
    monkeypatch: pytest.MonkeyPatch, name: str, raw: str, expected: bool
) -> None:
    monkeypatch.setenv(name, raw)
    assert getattr(_policy(), ENV[name]) is expected


@pytest.mark.parametrize("name", list(ENV))
def test_a_switch_that_is_neither_on_nor_off_stops_startup(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """It used to read as off, silently: a typo in REQUIRE_AUTH left loopback keyless."""
    monkeypatch.setenv(name, "nope")
    with pytest.raises((ConfigError, ValueError)):
        Settings()


def test_switches_are_independent(monkeypatch: pytest.MonkeyPatch) -> None:
    for combo in itertools.product([False, True], repeat=len(ENV)):
        for name, on in zip(ENV, combo, strict=True):
            monkeypatch.setenv(name, "1" if on else "0")
        policy = _policy()
        assert tuple(getattr(policy, attr) for attr in ENV.values()) == combo


def test_lists_are_split_and_trimmed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", " 10.0.0.1 , 10.0.0.2,, ")
    monkeypatch.setenv("NOTESMCP_ALLOWED_HOSTS", "Notes.LAN, ,box.local")
    policy = _policy()
    assert policy.trusted_proxies == frozenset({"10.0.0.1", "10.0.0.2"})
    assert policy.allowed_hosts == frozenset({"notes.lan", "box.local"})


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
