"""Setting a phone up: the app link, its QR code, and where the phone can reach us."""

from __future__ import annotations

import asyncio
import socket
from typing import TYPE_CHECKING
from urllib.parse import quote, urlsplit, urlunsplit

import segno

from notesmcp.core.errors import ValidationError
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import current_actor
from notesmcp.security.trust import is_loopback_host
from notesmcp.services import api_keys as key_service

if TYPE_CHECKING:
    from collections.abc import Awaitable

    from notesmcp.aggregator import AggregatorService
    from notesmcp.security.api_keys import APIKey, MintedKey

PHONE_LABEL = "Phone (connected from Settings)"
SIGNED_IN_PHONE_LABEL = "Phone (signed in with the password)"
DEVICE_NAME_MAX = 60


async def mint_phone_key(agg: AggregatorService, *, admin: bool = False) -> MintedKey:
    """A new phone key beside any in use; one from an earlier code that was never used is revoked.

    ``admin`` makes an admin key, which also runs this server's agents (the app then always locks).
    """
    return await key_service.new_key_for_label(
        agg, label=PHONE_LABEL, make=lambda: _make_phone_key(agg, admin=admin)
    )


def is_phone_key(key: APIKey) -> bool:
    """Whether a phone got this key, from the QR code or by signing in with the password."""
    return key.kind == "person" and key.label in (PHONE_LABEL, SIGNED_IN_PHONE_LABEL)


async def name_own_phone(agg: AggregatorService, name: str) -> None:
    """Keep what the phone making this call is called ("Pixel 8"), shown in Settings, Phone."""
    shown = " ".join("".join(c if c.isprintable() else " " for c in name).split())
    if not shown or len(shown) > DEVICE_NAME_MAX:
        raise ValidationError(
            field="device_name", reason=f"must be 1 to {DEVICE_NAME_MAX} characters"
        )
    actor = current_actor()
    keys = await ak.list_keys(agg.cache) if actor is not None else []
    own = next((k for k in keys if actor is not None and k.prefix == actor.prefix), None)
    if own is None or not is_phone_key(own):
        raise ValidationError(field="key", reason="only a phone's own key can be named")
    if own.device_name != shown:
        await agg.cache.set_api_key_device(own.prefix, shown)


async def signed_in_phone_key(agg: AggregatorService, *, admin: bool) -> MintedKey:
    """The key for a phone that signed in with the password and a code: a new one each time,
    listed in Settings, Phone beside QR-connected phones."""
    return await _make_phone_key(agg, admin=admin, label=SIGNED_IN_PHONE_LABEL)


async def revoke_signed_in_phones(agg: AggregatorService) -> int:
    """End every phone key got by signing in with the password; returns how many.

    A password change or "sign out everywhere" must end what the old credentials gave, and those
    keys never expire. Keys paired from the QR code were handed over on purpose and stay.
    """
    phones = await key_service.live_keys(agg, SIGNED_IN_PHONE_LABEL)
    for key in phones:
        await ak.revoke(agg.cache, prefix=key.prefix)
    return len(phones)


def _make_phone_key(
    agg: AggregatorService, *, admin: bool, label: str = PHONE_LABEL
) -> Awaitable[MintedKey]:
    scope = "admin" if admin else "write"
    return key_service.mint(agg, label=label, scope=scope, expires_at=None, kind="person")


def deep_link(base_url: str, token: str) -> str:
    """The ``notesmcp://connect`` link the app reads: the server address and the key."""
    return (
        f"notesmcp://connect?url={quote(base_url.rstrip('/'), safe='')}&key={quote(token, safe='')}"
    )


def qr_svg(
    text: str, *, title: str = "QR code to connect the phone", fits_box: bool = False
) -> str:
    """The text as an inline SVG QR code (dark on light so any camera reads it in either theme).

    ``fits_box`` leaves the size to the page, so a longer link does not make a bigger picture."""
    return str(
        segno.make(text, error="m").svg_inline(
            scale=5, border=3, dark="#111111", light="#ffffff", title=title, omitsize=fits_box
        )
    )


def _stays_local(host: str | None) -> bool:
    """No host set (the server's own default) or a loopback address."""
    return not host or is_loopback_host(host)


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
            and not _stays_local(address)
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
    if _stays_local(host):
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
    if not _stays_local(host):
        return base_url.rstrip("/"), True
    if candidates:
        return with_host(base_url, candidates[0]), True
    return base_url.rstrip("/"), False
