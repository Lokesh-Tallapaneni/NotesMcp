"""Who may speak for a client through ``X-Forwarded-For``.

One definition used by the API-key gate and the dashboard IP allowlist, so the two cannot drift.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from notesmcp.security._flags import env_flag

# Peer addresses, never a Host header: over TCP a peer is an IP, so "testclient" (the in-process
# test client's peer) cannot be claimed by a real caller.
LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
_TRUSTED_PROXIES_ENV: Final = "NOTESMCP_TRUSTED_PROXIES"
_TRUST_PROXY_ENV: Final = "NOTESMCP_TRUST_PROXY_HEADERS"
_REQUIRE_AUTH_ENV: Final = "NOTESMCP_REQUIRE_AUTH"
_ALLOW_UNAUTH_ENV: Final = "NOTESMCP_ALLOW_UNAUTHENTICATED_API"


@dataclass(frozen=True, slots=True)
class TrustPolicy:
    """Every environment switch that decides who is trusted, read together at one point.

    ``NOTESMCP_TRUST_PROXY_HEADERS`` believes ``X-Forwarded-For`` from a loopback peer,
    ``NOTESMCP_TRUSTED_PROXIES`` names the proxy peers whose header is believed,
    ``NOTESMCP_REQUIRE_AUTH`` demands a key even from loopback, and
    ``NOTESMCP_ALLOW_UNAUTHENTICATED_API`` is the explicit open-API escape hatch.
    """

    trust_proxy_headers: bool = False
    trusted_proxies: frozenset[str] = frozenset()
    require_auth: bool = False
    allow_unauthenticated: bool = False

    @classmethod
    def from_env(cls) -> TrustPolicy:
        """The policy the process environment describes right now."""
        return cls(
            trust_proxy_headers=env_flag(_TRUST_PROXY_ENV),
            trusted_proxies=trusted_proxy_peers(),
            require_auth=env_flag(_REQUIRE_AUTH_ENV),
            allow_unauthenticated=env_flag(_ALLOW_UNAUTH_ENV),
        )

    def may_forward(self, peer_host: str) -> bool:
        """True when ``X-Forwarded-For`` from this socket peer can be believed."""
        if self.trusted_proxies:
            return peer_host in self.trusted_proxies
        return self.trust_proxy_headers and peer_host in LOOPBACK_HOSTS

    def client_address(self, peer_host: str, headers: Mapping[str, str]) -> str:
        """The caller's address: what a believed proxy appended to X-Forwarded-For, else the peer.

        Only the right-most entry is read; the ones before it are whatever the client sent.
        """
        if self.may_forward(peer_host):
            last = (headers.get("x-forwarded-for") or "").rsplit(",", 1)[-1].strip()
            if last:
                return last
        return peer_host

    def is_https(self, scheme: str, peer_host: str, headers: Mapping[str, str]) -> bool:
        """True when the browser reached us over TLS, directly or through a believed proxy."""
        if scheme.lower() == "https":
            return True
        if not self.may_forward(peer_host):
            return False
        proto = (headers.get("x-forwarded-proto") or "").rsplit(",", 1)[-1].strip().lower()
        return proto == "https"

    def uvicorn_forwarded_ips(self) -> list[str] | None:
        """Peers uvicorn may take the client address and scheme from; None turns that off."""
        if self.trusted_proxies:
            return sorted(self.trusted_proxies)
        if self.trust_proxy_headers:
            return ["127.0.0.1", "::1"]
        return None


def request_policy(request: Any) -> TrustPolicy:
    """The policy for one request: read from the environment once, kept on ``request.state``."""
    state = getattr(request, "state", None)
    policy = getattr(state, "trust_policy", None)
    if isinstance(policy, TrustPolicy):
        return policy
    policy = TrustPolicy.from_env()
    if state is not None:
        state.trust_policy = policy
    return policy


def trusted_proxy_peers() -> frozenset[str]:
    """Peer addresses declared as proxies (``NOTESMCP_TRUSTED_PROXIES``); may be empty."""
    raw = os.environ.get(_TRUSTED_PROXIES_ENV, "")
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


def peer_may_forward(peer_host: str, *, flag_enabled: bool) -> bool:
    """True when ``X-Forwarded-For`` from this socket peer can be believed.

    With a declared proxy list only those peers count. With only the same-box flag, the socket
    peer itself must be loopback: a remote host connecting directly can send any header it likes.
    """
    return TrustPolicy(
        trust_proxy_headers=flag_enabled, trusted_proxies=trusted_proxy_peers()
    ).may_forward(peer_host)
