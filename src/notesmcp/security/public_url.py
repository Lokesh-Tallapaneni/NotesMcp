"""The guard for every address this server connects to on a user's behalf.

http(s) only, no credentials in the URL, and every address the host resolves to must be public;
the request is then pinned to the address that was checked (``Host`` header and SNI keep the
name), so a DNS answer that changes between the check and the send cannot redirect it.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from typing import Any, Final
from urllib.parse import urlsplit

import httpx

from notesmcp.core.errors import NotFoundError, ValidationError

MAX_URL_LEN: Final[int] = 2000
_BAD_HOST_CHARS: Final = re.compile(r"[\s\x00-\x1f\x7f/\\@]")
# IPv4-compatible, IPv4-mapped, IPv4-translated and NAT64: the last 32 bits are an IPv4 address.
_EMBEDS_IPV4: Final = tuple(
    ipaddress.IPv6Network(n) for n in ("::/96", "::ffff:0:0/96", "::ffff:0:0:0/96", "64:ff9b::/96")
)
NOT_PUBLIC: Final[str] = "that address is not a public web server"

# Reserved, private and metadata ranges rejected explicitly, so the guard does not depend on the
# running interpreter's ``is_global`` being current: CPython before 3.11.9 / 3.12.3 (CVE-2024-4032)
# classified 100.64.0.0/10 as global, and some clouds expose instance metadata inside that
# range and at the link-local 169.254.0.0/16 (AWS/GCP/Azure).
_FORBIDDEN_NETS: Final = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "240.0.0.0/4",
        "::1/128",
        "::/128",
        "fc00::/7",
        "fe80::/10",
    )
)

# The two public anycast addresses inside 192.0.0.0/24 (RFC 7723, RFC 8155).
_PUBLIC_IN_FORBIDDEN: Final = frozenset(
    ipaddress.ip_address(a)
    for a in (
        "192.0.0.9",  # personal-scan: allow
        "192.0.0.10",  # personal-scan: allow
    )
)
# This computer and the networks a person runs: loopback, private, link-local and the shared
# range VPNs such as Tailscale hand out.
_LOOPBACK_V6: Final = ipaddress.IPv6Address("::1")
_LOCAL_NETS: Final = tuple(
    ipaddress.ip_network(n)
    for n in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "100.64.0.0/10",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)


def _unwrapped(address: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """The address, or the IPv4 one an IPv6 address carries (``::1`` stays itself)."""
    ip = ipaddress.ip_address(address)
    carries = isinstance(ip, ipaddress.IPv6Address) and any(ip in net for net in _EMBEDS_IPV4)
    if carries and ip != _LOOPBACK_V6:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def is_public(address: str) -> bool:
    ip = _unwrapped(address)
    if any(ip in net for net in _FORBIDDEN_NETS) and ip not in _PUBLIC_IN_FORBIDDEN:
        return False
    return ip.is_global and not ip.is_multicast


def is_on_local_network(address: str) -> bool:
    """Whether ``address`` is this computer or its network, where plain http may carry secrets.

    Not the opposite of ``is_public``: a reserved address is neither.
    """
    ip = _unwrapped(address)
    return any(ip in net for net in _LOCAL_NETS)


def check_url(url: str) -> tuple[httpx.URL, str, int]:
    """The parsed URL, its host and port; refuses anything but a plain http(s) address."""
    if len(url) > MAX_URL_LEN:
        raise ValidationError(field="url", reason=f"must be <= {MAX_URL_LEN} chars")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValidationError(field="url", reason="must be an http or https address")
    if parts.username or parts.password:
        raise ValidationError(field="url", reason="must not contain credentials")
    if _BAD_HOST_CHARS.search(parts.hostname):
        raise ValidationError(field="url", reason="not a valid web address")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise ValidationError(field="url", reason="not a valid web address") from exc
    return httpx.URL(url), parts.hostname, port


async def resolve_addresses(host: str, port: int) -> list[str]:
    """Every address ``host`` resolves to, the one a send uses first; NotFoundError for none."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise NotFoundError(f"could not resolve {host}") from exc
    return [str(info[4][0]).split("%")[0] for info in infos]


async def resolve_public(host: str, port: int, *, allow_private: bool = False) -> str:
    """The first address ``host`` resolves to, after checking that all of them are public.

    ``allow_private`` lets a LAN or loopback address through (a self-hosted receiver).
    """
    addresses = await resolve_addresses(host, port)
    if not addresses or not (allow_private or all(is_public(a) for a in addresses)):
        raise ValidationError(field="url", reason=NOT_PUBLIC)
    return addresses[0]


def pinned_request(
    http: httpx.AsyncClient,
    method: str,
    target: httpx.URL,
    host: str,
    port: int,
    address: str,
    **kwargs: Any,
) -> httpx.Request:
    """A request to ``target`` sent to ``address``, still naming ``host`` to the server."""
    headers = dict(kwargs.pop("headers", None) or {})
    headers["Host"] = host if port in (80, 443) else f"{host}:{port}"
    return http.build_request(
        method,
        target.copy_with(host=address),
        headers=headers,
        extensions={"sni_hostname": host},
        **kwargs,
    )  # fmt: skip


__all__ = [
    "MAX_URL_LEN",
    "NOT_PUBLIC",
    "check_url",
    "is_on_local_network",
    "is_public",
    "pinned_request",
    "resolve_public",
]
