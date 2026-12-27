"""The friendly block printed when the web app starts (what a self-hosted app tells you first)."""

from __future__ import annotations

from pathlib import Path


def open_url(host: str, port: int) -> str:
    """The address to open on this machine (a wildcard bind is reached through loopback)."""
    shown = "127.0.0.1" if host in {"0.0.0.0", "::", ""} else host
    if ":" in shown and not shown.startswith("["):
        shown = f"[{shown}]"  # an IPv6 address needs brackets in a URL (RFC 3986 3.2.2)
    return f"http://{shown}:{port}"


def key_location(source: str, path: Path | str | None) -> str:
    """One sentence on where the master key lives."""
    if source == "env":
        return "The master key is set by the NOTESMCP_MASTER_KEY environment variable."
    return f"The master key is in {path}. It encrypts your source credentials; keep it safe."


def welcome_banner(*, base_url: str, setup_url: str | None, key_where: str) -> str:
    """The text block; ``setup_url`` is given only while no sign-in password has been chosen."""
    lines = ["", "  NotesMCP is running.", "", f"    Open      {base_url}"]
    if setup_url:
        lines += [
            "    First time? Choose a sign-in password here (works only on this computer):",
            f"              {setup_url}",
        ]
    else:
        lines += [f"    Sign in   {base_url}/settings/login"]
    lines += [
        "",
        f"  {key_where}",
        f"  Connect Claude or a phone: Settings > AI tools or Phone, or open {base_url}/welcome.",
        "",
    ]
    return "\n".join(lines)
