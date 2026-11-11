"""Who may speak for a client through ``X-Forwarded-For``.

One definition used by the API-key gate and the dashboard IP allowlist, so the two cannot drift.
"""

from __future__ import annotations

import os
from typing import Final

LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
_TRUSTED_PROXIES_ENV: Final = "NOTESMCP_TRUSTED_PROXIES"


def trusted_proxy_peers() -> frozenset[str]:
    """Peer addresses declared as proxies (``NOTESMCP_TRUSTED_PROXIES``); may be empty."""
    raw = os.environ.get(_TRUSTED_PROXIES_ENV, "")
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


def peer_may_forward(peer_host: str, *, flag_enabled: bool) -> bool:
    """True when ``X-Forwarded-For`` from this socket peer can be believed.

    With a declared proxy list only those peers count. With only the same-box flag, the socket
    peer itself must be loopback: a remote host connecting directly can send any header it likes.
    """
    proxies = trusted_proxy_peers()
    if proxies:
        return peer_host in proxies
    return flag_enabled and peer_host in LOOPBACK_HOSTS
