"""Startup safety checks for the web server."""

from __future__ import annotations

import ipaddress
import logging
from typing import TYPE_CHECKING

from notesmcp.core.errors import ConfigError
from notesmcp.security.api_keys import has_any_active_key
from notesmcp.security.trust import TrustPolicy

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

__all__ = ["check_bind_safety", "is_loopback_host"]

_ALLOW_UNAUTH_ENV = "NOTESMCP_ALLOW_UNAUTHENTICATED_API"


def is_loopback_host(host: str) -> bool:
    """True for ``localhost`` and loopback IP literals; hostnames and wildcards are not."""
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


async def check_bind_safety(host: str, cache: UnifiedCache) -> None:
    """Refuse to listen beyond loopback while the API would be reachable without a key.

    Mint a key first (``notesmcp --mint-key LABEL``) or set
    ``NOTESMCP_ALLOW_UNAUTHENTICATED_API=1`` to accept the risk explicitly.
    """
    if is_loopback_host(host):
        return
    if TrustPolicy.from_env().allow_unauthenticated:
        logger.warning("unauthenticated_api_on_public_bind", extra={"host": host})
        return
    if await has_any_active_key(cache):
        return
    raise ConfigError(
        f"refusing to listen on {host!r} with no API key minted: remote callers could not "
        "authenticate. Run `notesmcp --mint-key LABEL` first, or set "
        f"{_ALLOW_UNAUTH_ENV}=1 to accept an open API."
    )
