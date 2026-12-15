"""Who can reach this NotesMCP (Settings, Network, and the first-run steps)."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel


class PhoneSetupResponse(WireModel):
    # The address the phone uses, and the app link carrying it and the key (shown once).
    address: str
    link: str
    qr_svg: str
    other_addresses: list[str]
    key_prefix: str


class ReachResponse(WireModel):
    # "local" (this computer), "home" (the local network) or "internet".
    mode: str
    public_url: str | None
    # "domain" (Caddy with a certificate) or "tunnel", in internet mode.
    via: str | None
    # The loopback port a tunnel or Caddy connects to; every caller there needs a key.
    public_port: int
    # The internet ways offered here: an own domain needs ports 80 and 443.
    internet_options: list[str]
    # The environment variable that fixes the address, so the choice cannot be changed here.
    locked_by: str | None
    # The saved choice differs from how the running server listens.
    restart_needed: bool
    firewall_note: str | None
    # Whether the desktop app starts at sign-in; null outside the desktop app.
    start_at_sign_in: bool | None
    # Why HTTPS for the own domain is not running (Caddy could not start or stopped).
    https_problem: str | None = None
    # Home mode: how the phone connects (null when this computer has no network address).
    phone: PhoneSetupResponse | None
    note: str | None


class StartAtSignInResponse(WireModel):
    enabled: bool
