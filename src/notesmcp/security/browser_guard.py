"""Keeps a web page in the user's own browser from borrowing the keyless loopback trust.

A request from this machine needs no API key, so a page the user opens in their browser can ask for
the same power: either by posting across sites, or by pointing its own domain at 127.0.0.1 so the
browser treats the API as same-origin (DNS rebinding). Two checks close both, for loopback callers
that bring no key:

* the ``Host`` header must name this machine (or a host declared in ``NOTESMCP_ALLOWED_HOSTS``);
* a state-changing request must not announce itself as cross-site (``Sec-Fetch-Site``) or carry an
  ``Origin`` other than its own ``Host``.

Command-line clients send none of these headers, so they are unaffected.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Final
from urllib.parse import urlparse

ALLOWED_HOSTS_ENV: Final = "NOTESMCP_ALLOWED_HOSTS"
# Only names that always mean this machine: a single-label name such as "testserver" can be
# answered on a hostile LAN (LLMNR, mDNS, a search suffix) and rebound to 127.0.0.1.
_OWN_NAMES: Final[frozenset[str]] = frozenset({"localhost", "127.0.0.1", "::1"})
_CROSS_SITE: Final[frozenset[str]] = frozenset({"cross-site", "same-site"})


def _hostname(host_header: str) -> str:
    """The name in a ``Host`` value, without the port (``[::1]:8765`` gives ``::1``)."""
    value = host_header.strip().lower()
    if value.startswith("["):
        return value[1 : value.find("]")] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def _declared_hosts() -> frozenset[str]:
    raw = os.environ.get(ALLOWED_HOSTS_ENV, "")
    return frozenset(part.strip().lower() for part in raw.split(",") if part.strip())


def host_refusal(headers: Mapping[str, str]) -> str | None:
    """A reason when the ``Host`` header does not name this machine, else None."""
    host = _hostname(headers.get("host", ""))
    if host in _OWN_NAMES or host in _declared_hosts():
        return None
    return f"Host {host or '(missing)'!r} is not this server; set {ALLOWED_HOSTS_ENV} to allow it."


def cross_site_refusal(headers: Mapping[str, str]) -> str | None:
    """A reason when a browser marks this request as coming from another site, else None."""
    if headers.get("sec-fetch-site", "").strip().lower() in _CROSS_SITE:
        return "This request came from another site."
    origin = headers.get("origin", "").strip()
    if origin and origin != "null":
        if urlparse(origin).netloc.lower() != headers.get("host", "").strip().lower():
            return "This request's Origin is not this server."
    elif origin == "null":
        return "This request has an opaque Origin."
    return None
