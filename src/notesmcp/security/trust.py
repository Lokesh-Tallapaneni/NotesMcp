"""Who is trusted: who may speak for a client through ``X-Forwarded-For``, and whether a caller
is on this computer.

The one owner of that decision, used by the API-key gate, the dashboard gate, sign-in, the
WebSocket upgrade and the desktop controls, so they cannot drift (guarded by
tests/security/test_trust_has_one_owner.py).
"""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from notesmcp.config import Settings

# Peer addresses, never a Host header: over TCP a peer is an IP, so "testclient" (the in-process
# test client's peer) cannot be claimed by a real caller.
LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
XFF_HEADER: Final[str] = "x-forwarded-for"
# Any of these means a proxy stands between the caller and this server.
FORWARDED_HEADERS: Final[tuple[str, ...]] = ("x-forwarded-for", "forwarded", "x-real-ip")


def is_loopback_ip(value: str) -> bool:
    """A loopback IP literal (``127.0.0.1``, ``::1``, ``[::1]``); names are not."""
    try:
        return ipaddress.ip_address(value.strip("[]")).is_loopback
    except ValueError:
        return False


def is_loopback_host(host: str) -> bool:
    """``localhost`` or a loopback IP literal: an address that stays on this computer. Other
    names and wildcards (``0.0.0.0``) are not."""
    return host.lower() == "localhost" or is_loopback_ip(host)


@dataclass(frozen=True, slots=True)
class TrustPolicy:
    """Every switch that decides who is trusted, read together from ``Settings``.

    They are settings like any other, so the environment, ``.env`` and ``config.toml`` set them
    with the usual precedence: ``trust_proxy_headers`` believes ``X-Forwarded-For`` from a
    loopback peer, ``trusted_proxies`` names the proxy peers whose header is believed,
    ``require_auth`` demands a key even from loopback, ``allow_unauthenticated`` is the explicit
    open-API escape hatch, ``allowed_hosts`` names hosts besides this machine that browsers may
    use, and ``gating_disabled`` is the lockout escape hatch.
    """

    trust_proxy_headers: bool = False
    trusted_proxies: frozenset[str] = frozenset()
    require_auth: bool = False
    allow_unauthenticated: bool = False
    allowed_hosts: frozenset[str] = frozenset()
    gating_disabled: bool = False

    @classmethod
    def from_settings(cls, settings: Settings) -> TrustPolicy:
        """The policy ``settings`` describe."""
        return cls(
            trust_proxy_headers=settings.trust_proxy_headers,
            trusted_proxies=_names(settings.trusted_proxies),
            require_auth=settings.require_auth,
            allow_unauthenticated=settings.allow_unauthenticated_api,
            allowed_hosts=frozenset(h.lower() for h in _names(settings.allowed_hosts)),
            gating_disabled=settings.disable_gating,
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

    def is_local(self, client: object | None, headers: Mapping[str, str]) -> bool:
        """Whether the caller of an HTTP request or WebSocket upgrade is on this computer.

        - No socket peer is the in-process test client only when its Host is ``testclient``;
          any other missing peer (an unusual transport) is remote, so the gate still applies.
        - Forwarding headers from a peer that may not forward mean an undeclared proxy: the real
          client is unknown, so it is not local.
        - From a peer that may forward, the right-most ``X-Forwarded-For`` entry (what our own
          proxy appended) decides, and only a loopback IP literal counts: the entries before it
          are whatever the client sent.
        """
        if client is None:
            return (headers.get("host") or "").split(":")[0].lower() == "testclient"
        host = str(getattr(client, "host", "") or "")
        forwarded = any(headers.get(name) for name in FORWARDED_HEADERS)
        trusted = self.may_forward(host)
        if forwarded and not trusted:
            return False
        if trusted:
            xff = headers.get(XFF_HEADER, "")
            if forwarded and not xff:
                return False  # a proxy we cannot read the client address from
            if xff:
                return is_loopback_ip(xff.rsplit(",", 1)[-1].strip())
        return host in LOOPBACK_HOSTS

    def is_unproxied_local(self, peer_host: str, headers: Mapping[str, str]) -> bool:
        """On this computer and not through any proxy, even one on this computer: what sign-in
        exempts from its backoff. A request a proxy forwarded has some other real sender."""
        if peer_host not in LOOPBACK_HOSTS or self.may_forward(peer_host):
            return False
        return not any(headers.get(name) for name in FORWARDED_HEADERS)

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


def request_policy(conn: Any) -> TrustPolicy:
    """The policy for one request or WebSocket: the app's (built from its Settings by create_app),
    kept on the connection's state. An app not built by create_app reads Settings once here."""
    state = getattr(conn, "state", None)
    policy = getattr(state, "trust_policy", None)
    if isinstance(policy, TrustPolicy):
        return policy
    app_state = getattr(getattr(conn, "app", None), "state", None)
    policy = getattr(app_state, "trust_policy", None)
    if not isinstance(policy, TrustPolicy):
        from notesmcp.config import Settings

        policy = TrustPolicy.from_settings(Settings())
    if state is not None:
        state.trust_policy = policy
    return policy


def _names(raw: str) -> frozenset[str]:
    """A comma-separated list as a set, blanks dropped."""
    return frozenset(part.strip() for part in raw.split(",") if part.strip())
