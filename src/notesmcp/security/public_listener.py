"""The public listener: the port Caddy or a tunnel connects to, where every caller is remote.

The main port decides "local" from the peer address and forwarding headers. A raw-TCP tunnel
(SSH ``-R``, frp, a TCP Funnel) adds no headers and connects from loopback, so on the main port
every internet caller would look local. On this port nobody does: a key or a sign-in is always
needed, whatever the peer or the headers say.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Awaitable, Callable
from typing import Any, Final

Scope = dict[str, Any]
ASGIApp = Callable[[Scope, Any, Any], Awaitable[None]]

# Not an address, so no check can mistake it for this machine.
UNKNOWN_CALLER: Final[str] = "public-listener"
_FORWARDED: Final[frozenset[bytes]] = frozenset(
    {b"x-forwarded-for", b"x-forwarded-proto", b"x-forwarded-host", b"forwarded", b"x-real-ip"}
)


def _caller(headers: list[tuple[bytes, bytes]]) -> str:
    """The right-most X-Forwarded-For entry (what the proxy saw) unless it is loopback."""
    values = [v for k, v in headers if k == b"x-forwarded-for"]
    if not values:
        return UNKNOWN_CALLER
    last = values[-1].decode("latin-1").rsplit(",", 1)[-1].strip().strip("[]")
    try:
        address = ipaddress.ip_address(last)
    except ValueError:
        return UNKNOWN_CALLER
    return UNKNOWN_CALLER if address.is_loopback or address.is_unspecified else str(address)


def mark_remote(app: ASGIApp, *, scheme: str) -> ASGIApp:
    """Wrap ``app`` so each HTTP or WebSocket caller is remote, seen over ``scheme``."""

    async def public(scope: Scope, receive: Any, send: Any) -> None:
        if scope["type"] in ("http", "websocket"):
            headers = list(scope.get("headers") or [])
            scope = dict(scope)
            scope["client"] = (_caller(headers), 0)
            scope["headers"] = [(k, v) for k, v in headers if k not in _FORWARDED]
            secure = scheme == "https"
            if scope["type"] == "websocket":
                scope["scheme"] = "wss" if secure else "ws"
            else:
                scope["scheme"] = scheme
        await app(scope, receive, send)

    return public


__all__ = ["UNKNOWN_CALLER", "mark_remote"]
