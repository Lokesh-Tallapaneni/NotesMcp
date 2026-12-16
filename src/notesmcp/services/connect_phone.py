"""Setting a phone up: the app link, its QR code, and where the phone can reach us."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import TYPE_CHECKING
from urllib.parse import quote, urlsplit, urlunsplit

import segno

from notesmcp.services import api_keys as key_service
from notesmcp.services.api_keys import ExistingKey, LabelledKey

if TYPE_CHECKING:
    from collections.abc import Awaitable

    from notesmcp.aggregator import AggregatorService
    from notesmcp.security.api_keys import MintedKey

PHONE_LABEL = "Phone (connected from Settings)"


async def phone_key(
    agg: AggregatorService, existing: ExistingKey, replaces: str | None = None
) -> LabelledKey:
    """The phone's person key: kept when a phone uses it, unless another phone or a new key is
    asked for; one from an earlier try that was never used is replaced."""
    return await key_service.key_for_label(
        agg,
        label=PHONE_LABEL,
        existing=existing,
        replaces=replaces,
        make=lambda: _make_phone_key(agg),
    )


async def mint_phone_key(agg: AggregatorService) -> MintedKey:
    """A new phone key beside any in use (the network changed, a phone may be added); a key
    from an earlier try that was never used is revoked."""
    return await key_service.new_key_for_label(
        agg, label=PHONE_LABEL, make=lambda: _make_phone_key(agg)
    )


def _make_phone_key(agg: AggregatorService) -> Awaitable[MintedKey]:
    return key_service.mint(agg, label=PHONE_LABEL, scope="write", expires_at=None, kind="person")


def deep_link(base_url: str, token: str) -> str:
    """The ``notesmcp://connect`` link the app reads: the server address and the key."""
    return (
        f"notesmcp://connect?url={quote(base_url.rstrip('/'), safe='')}&key={quote(token, safe='')}"
    )


def qr_svg(text: str) -> str:
    """The text as an inline SVG QR code (dark on light so any camera reads it in either theme)."""
    return str(
        segno.make(text, error="m").svg_inline(
            scale=5, border=3, dark="#111111", light="#ffffff", title="QR code to connect the phone"
        )
    )


def is_loopback_host(host: str | None) -> bool:
    if not host:
        return True
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


async def local_addresses() -> list[str]:
    """IPv4 addresses of this computer a phone might reach (LAN, Tailscale), most likely first."""
    # The host-name lookup can wait on DNS for seconds, so it runs in a worker thread.
    return await asyncio.to_thread(_local_addresses_blocking)


def _local_addresses_blocking() -> list[str]:
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # no packet is sent; it picks the outbound interface
            found.append(probe.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(str(info[4][0]))
    except OSError:
        pass
    unique: list[str] = []
    for address in found:
        if (
            address not in unique
            and not is_loopback_host(address)
            and not address.startswith("169.254.")
        ):
            unique.append(address)
    return unique


def reachable_addresses(bind_host: str, candidates: list[str]) -> list[str]:
    """The addresses of this computer a phone could use, given where the server listens.

    A server bound to 127.0.0.1 answers only this computer, whatever other addresses it has; one
    bound to every interface answers all of them; one bound to a single address answers just that.
    """
    host = bind_host.strip().strip("[]")
    if host in ("", "0.0.0.0", "::"):
        return candidates
    if is_loopback_host(host):
        return []
    return [host]


def with_host(base_url: str, host: str) -> str:
    """``base_url`` pointing at ``host`` instead (same scheme and port)."""
    parts = urlsplit(base_url)
    port = f":{parts.port}" if parts.port else ""
    return urlunsplit((parts.scheme, f"{host}{port}", "", "", ""))


def phone_base_url(base_url: str, candidates: list[str]) -> tuple[str, bool]:
    """The address to put in the QR code and whether it is reachable from a phone.

    A page opened on 127.0.0.1 cannot be reached from a phone, so the first local address stands in.
    """
    host = urlsplit(base_url).hostname
    if not is_loopback_host(host):
        return base_url.rstrip("/"), True
    if candidates:
        return with_host(base_url, candidates[0]), True
    return base_url.rstrip("/"), False
