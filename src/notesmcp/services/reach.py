"""Who can reach this NotesMCP: this computer, the home network, or the internet.

The choice is saved in ``config.toml`` (``web_host``, ``access_mode``, ``public_url``,
``internet_via``) and takes effect when the server restarts; the desktop app restarts itself.
"""

from __future__ import annotations

import asyncio
import os
import socket
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal
from urllib.parse import urlsplit

import httpx

from notesmcp.config import Settings
from notesmcp.config_file import update_config_toml
from notesmcp.core.errors import ConfigError, ReleaseVerificationError, ValidationError
from notesmcp.services import connect_phone

if TYPE_CHECKING:
    from notesmcp.aggregator import AggregatorService

ReachMode = Literal["local", "home", "internet"]
InternetVia = Literal["domain", "tunnel"]

HOST_ENV: Final[str] = "NOTESMCP_WEB_HOST"
# Set by the systemd unit of a system install, which may open ports 80 and 443.
SERVICE_ENV: Final[str] = "NOTESMCP_SERVICE"
_HOST_FOR: Final[dict[str, str]] = {
    "local": "127.0.0.1",
    "home": "0.0.0.0",
    "internet": "127.0.0.1",
}
FIREWALL_NOTE: Final[str] = (
    "Windows asks once whether NotesMCP may use your network: choose Allow, for private networks."
)
NO_NETWORK_NOTE: Final[str] = (
    "This computer has no network address right now, so a phone cannot find it. Connect to your "
    "Wi-Fi, then open Settings, MCP server, Connect a phone."
)


@dataclass(frozen=True, slots=True)
class PhoneSetup:
    """How the phone connects: the address, the app link with its key, and its QR code."""

    address: str
    link: str
    qr_svg: str
    other_addresses: list[str]
    key_prefix: str


@dataclass(frozen=True, slots=True)
class ReachView:
    mode: ReachMode
    public_url: str | None
    via: InternetVia | None
    public_port: int
    internet_options: list[str]
    locked_by: str | None
    restart_needed: bool
    firewall_note: str | None
    start_at_sign_in: bool | None
    phone: PhoneSetup | None = None
    note: str | None = None
    # Why HTTPS for the own domain is not running (Caddy could not start or stopped).
    https_problem: str | None = None


def internet_options(*, platform: str = sys.platform, is_root: bool | None = None) -> list[str]:
    """The ways to the internet here: an own domain needs ports 80 and 443 (root on Linux).

    The system service (``--install-service`` as root) runs as its own user but may open them.
    """
    if platform == "win32" or os.environ.get(SERVICE_ENV) == "system":
        return ["domain", "tunnel"]
    root = (os.geteuid() == 0) if is_root is None and hasattr(os, "geteuid") else bool(is_root)
    return ["domain", "tunnel"] if root else ["tunnel"]


def _locked_by() -> str | None:
    return HOST_ENV if os.environ.get(HOST_ENV) else None


def read_reach(
    running: Settings, *, start_at_sign_in: bool | None, https_problem: str | None = None
) -> ReachView:
    """The saved choice, and whether the running server still listens the old way."""
    saved = Settings()
    return ReachView(
        mode=saved.access_mode,
        public_url=saved.public_url,
        via=saved.internet_via,
        public_port=saved.public_port,
        internet_options=internet_options(),
        locked_by=_locked_by(),
        restart_needed=(saved.web_host, saved.access_mode, saved.public_url, saved.internet_via)
        != (running.web_host, running.access_mode, running.public_url, running.internet_via),
        firewall_note=FIREWALL_NOTE
        if saved.access_mode == "home" and sys.platform == "win32"
        else None,
        start_at_sign_in=start_at_sign_in,
        https_problem=https_problem,
    )


def _https_address(public_url: str | None) -> str:
    parts = urlsplit((public_url or "").strip())
    if parts.scheme != "https" or not parts.hostname:
        raise ValidationError(
            field="public_url", reason="must be an https address, like https://notes.example.com"
        )
    return f"https://{parts.netloc}{parts.path.rstrip('/')}"


async def _phone_setup(agg: AggregatorService, port: int) -> PhoneSetup | None:
    candidates = await connect_phone.local_addresses()
    if not candidates:
        return None
    minted = await connect_phone.mint_phone_key(agg)
    addresses = [connect_phone.with_host(f"http://127.0.0.1:{port}", a) for a in candidates]
    link = connect_phone.deep_link(addresses[0], minted.token)
    return PhoneSetup(
        address=addresses[0],
        link=link,
        qr_svg=connect_phone.qr_svg(link),
        other_addresses=addresses[1:],
        key_prefix=minted.prefix,
    )


def check_reach(mode: ReachMode, *, via: InternetVia | None, public_url: str | None) -> str | None:
    """Refuse a choice this server cannot take; the https address for internet mode."""
    locked = _locked_by()
    if locked is not None:
        raise ValidationError(
            field="mode", reason=f"{locked} is set in the environment; change it there instead"
        )
    if mode != "internet":
        return None
    if via not in internet_options():
        raise ValidationError(
            field="via", reason="an own domain needs ports 80 and 443; use a tunnel here"
        )
    return _https_address(public_url)


def _resolve(host: str) -> None:
    socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)


# Fetches and checks the HTTPS proxy for an own domain into the data folder; the desktop
# package provides it, so this layer does not import it.
HttpsInstaller = Callable[[Path], None]


async def prepare_domain(public_url: str, data_folder: Path, install_https: HttpsInstaller) -> None:
    """Before an own domain is saved: it resolves, and Caddy is fetched and checked now.

    Whether the name points at this computer cannot be told from here (a router's public
    address is not one of ours); Caddy reports that when it asks for the certificate.
    """
    host = urlsplit(public_url).hostname or ""
    try:
        await asyncio.to_thread(_resolve, host)
    except OSError as exc:
        raise ValidationError(
            field="public_url",
            reason=f"{host} does not resolve yet; point its DNS at this computer and try again",
        ) from exc
    try:
        await asyncio.to_thread(install_https, data_folder)
    except (ConfigError, ReleaseVerificationError, httpx.HTTPError, OSError) as exc:
        raise ValidationError(field="via", reason=f"HTTPS could not be set up: {exc}") from exc


def write_reach(mode: ReachMode, *, via: InternetVia | None, address: str | None) -> None:
    """Save a checked choice to ``config.toml`` (Settings and ``--setup`` write the same keys)."""
    update_config_toml(
        {
            "web_host": _HOST_FOR[mode],
            "access_mode": mode,
            "public_url": address,
            "internet_via": via if mode == "internet" else None,
        }
    )


async def save_reach(
    agg: AggregatorService,
    running: Settings,
    *,
    mode: ReachMode,
    via: InternetVia | None = None,
    public_url: str | None = None,
    start_at_sign_in: bool | None = None,
    install_https: HttpsInstaller,
) -> ReachView:
    """Save who can reach this server; home mode also makes the phone's key and QR code."""
    address = check_reach(mode, via=via, public_url=public_url)
    if via == "domain" and address is not None:
        await prepare_domain(address, running.sqlite_path.parent, install_https)
    phone = await _phone_setup(agg, running.web_port) if mode == "home" else None
    write_reach(mode, via=via, address=address)
    view = read_reach(running, start_at_sign_in=start_at_sign_in)
    note = NO_NETWORK_NOTE if mode == "home" and phone is None else None
    return replace(view, phone=phone, note=note)


__all__ = [
    "FIREWALL_NOTE",
    "PhoneSetup",
    "ReachView",
    "check_reach",
    "internet_options",
    "prepare_domain",
    "read_reach",
    "save_reach",
    "write_reach",
]
