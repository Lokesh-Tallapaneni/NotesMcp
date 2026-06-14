"""Per-request gating: IP allowlist (CIDR), origin allowlist, optional master-key gate.

Default behavior is permissive — empty allowlists / disabled master-key gate let
everything through (matches current behavior). Once an operator configures
restrictions via /settings/security, this middleware enforces them.
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING
from urllib.parse import quote, urlparse

from veloce import JSONResponse, RedirectResponse, Request, Response

from notesmcp.security.session import COOKIE_NAME, verify

if TYPE_CHECKING:
    from notesmcp.security.settings_store import AppSettingsStore


_DISABLE_ENV = "NOTESMCP_DISABLE_GATING"

Gate = Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]


def _is_disabled() -> bool:
    return os.environ.get(_DISABLE_ENV) == "1"


def _client_ip(request: Request, *, trust_proxy: bool) -> str:
    if trust_proxy:
        xff: str | None = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    client = getattr(request, "client", None)
    host = getattr(client, "host", None)
    return str(host) if host else ""


def _ip_allowed(ip: str, allowed_cidrs: tuple[str, ...]) -> bool:
    if not allowed_cidrs:
        return True
    if not ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for cidr in allowed_cidrs:
        try:
            if addr in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def _request_origin(request: Request) -> str | None:
    """Return scheme://host[:port] from the Origin or Referer header, else None."""
    origin: str | None = request.headers.get("origin")
    if origin:
        return origin.rstrip("/")
    ref: str | None = request.headers.get("referer")
    if not ref:
        return None
    parsed = urlparse(ref)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return None


def _origin_allowed(origin: str | None, allowed: tuple[str, ...]) -> bool:
    if not allowed or origin is None:
        return True
    return origin in allowed


def _forbidden_response(reason: str) -> Response:
    return JSONResponse({"error": reason}, status_code=403)


def _redirect_to_login(next_path: str) -> Response:
    return RedirectResponse(url=f"/settings/login?next={quote(next_path)}", status_code=303)


def build_gate(store: AppSettingsStore) -> Gate:
    """Build the per-request gating middleware bound to `store`."""

    async def gate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if _is_disabled():
            return await call_next(request)

        cfg = await store.snapshot()
        path = request.url.path

        # The login route is always reachable so the operator can sign in.
        if path.startswith("/settings/login"):
            return await call_next(request)

        ip = _client_ip(request, trust_proxy=cfg.trust_proxy_headers)
        if not _ip_allowed(ip, cfg.allowed_ips):
            return _forbidden_response("ip_not_allowed")

        if not _origin_allowed(_request_origin(request), cfg.allowed_origins):
            return _forbidden_response("origin_not_allowed")

        if cfg.require_master_key_for_dashboard:
            mk = os.environ.get("NOTESMCP_MASTER_KEY", "")
            cookie = request.cookies.get(COOKIE_NAME)
            if not verify(cookie, master_key=mk):
                return _redirect_to_login(path)

        return await call_next(request)

    return gate


__all__ = ["build_gate"]
