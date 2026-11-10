"""Header-based API key gate for ``/api/*`` routes.

Sits BEFORE the route dispatch so an invalid token never reaches a handler.
Web pages, ``/settings/*``, ``/health``, ``/webhooks/*``, ``/static/*``,
and the SSE stream are unaffected — they keep their existing
session-cookie / HMAC-signature / public posture.

Posture matrix:

+------------------+-----------------------+--------------------------------+
| Origin           | Active API keys?      | Behaviour                      |
+==================+=======================+================================+
| ``loopback``     | any                   | Allowed without a token        |
| (127.0.0.1, ::1) |                       | (process-owner trust model)    |
+------------------+-----------------------+--------------------------------+
| non-loopback     | no keys minted        | 401 with ``code=no_api_keys``  |
|                  |                       | unless ``NOTESMCP_ALLOW_       |
|                  |                       | UNAUTHENTICATED_API=1``        |
+------------------+-----------------------+--------------------------------+
| any              | keys exist + valid    | Allowed; ``last_used_at``      |
|                  | header                | stamped                        |
+------------------+-----------------------+--------------------------------+
| any              | keys exist + bad/no   | 401 with ``code=invalid_api_   |
|                  | header                | key`` or ``code=missing_api_   |
|                  |                       | key``                          |
+------------------+-----------------------+--------------------------------+

Two header names accepted: ``Authorization: Bearer nmcp_<prefix>.<secret>``
(matches OpenAI / GitHub) and ``X-NotesMCP-API-Key`` for clients that strip
``Authorization``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Final

from veloce import JSONResponse, Request, Response

from notesmcp.security.api_keys import has_any_active_key, verify
from notesmcp.security.scope import Actor, acting_as

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

_API_PREFIX: Final[str] = "/api/"
# The streamable-HTTP MCP transport is mounted at /mcp (exact path, plus
# /mcp/anything for any sub-routes the transport adds). Gated under the same
# trust model as /api/* — any non-loopback caller needs a valid token.
_MCP_EXACT: Final[str] = "/mcp"
_MCP_PREFIX: Final[str] = "/mcp/"


_METRICS_PATH: Final[str] = "/metrics"


def _is_gated_path(path: str) -> bool:
    return (
        path.startswith(_API_PREFIX)
        or path in {_MCP_EXACT, _METRICS_PATH}
        or path.startswith(_MCP_PREFIX)
    )


# Hosts considered "same process / same machine" for the trust model.
# `testclient` is Starlette/Veloce's in-process shim — safe to include here
# because `request.client.host` is the socket peer, not a resolvable hostname,
# so a real remote client cannot set it to the literal string "testclient".
_LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
_BEARER_HEADER: Final[str] = "authorization"
_X_API_KEY_HEADER: Final[str] = "x-notesmcp-api-key"
_XFF_HEADER: Final[str] = "x-forwarded-for"
_DISABLE_ENV: Final[str] = "NOTESMCP_ALLOW_UNAUTHENTICATED_API"
_TRUST_PROXY_ENV: Final[str] = "NOTESMCP_TRUST_PROXY_HEADERS"
_TRUSTED_PROXIES_ENV: Final[str] = "NOTESMCP_TRUSTED_PROXIES"
_REQUIRE_AUTH_ENV: Final[str] = "NOTESMCP_REQUIRE_AUTH"
# Headers a reverse proxy adds. Direct loopback callers never send them, so their presence
# without a configured proxy means the real peer is unknown and must be treated as remote.
_FORWARDED_HEADERS: Final[tuple[str, ...]] = ("x-forwarded-for", "forwarded", "x-real-ip")

Gate = Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]


_STATE_CHANGING_METHODS: Final[frozenset[str]] = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_XRW_HEADER: Final[str] = "x-requested-with"
_XRW_MARKER: Final[str] = "notesmcp"


def _is_cross_origin_csrf(request: Request) -> bool:
    """Return True if the request looks like a cross-origin browser POST.

    CSRF only matters when the browser is attaching AMBIENT credentials —
    i.e. a Cookie header the site set itself, which cross-origin pages can't
    read but WILL cause the browser to auto-attach. API clients (curl,
    agents, MCP tools, our own tests) don't send cookies, so we don't need
    to gate them.

    When a cookie IS present, a same-origin `fetch()` from our own pages
    sets either `X-Requested-With: NotesMCP` (our convention) OR uses
    `Content-Type: application/json` — neither of which a plain cross-origin
    HTML form can send without triggering a CORS preflight. Cross-origin
    form POSTs land here with `application/x-www-form-urlencoded` /
    `multipart/form-data` and no `X-Requested-With`; we reject those.

    Webhooks live under `/webhooks/*` and never reach this gate.
    """
    # No cookie = no ambient credential to abuse. Not a CSRF target.
    if not request.headers.get("cookie"):
        return False
    ctype = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if ctype == "application/json":
        return False
    xrw = (request.headers.get(_XRW_HEADER) or "").strip().lower()
    return xrw != _XRW_MARKER


def _trust_proxy_headers() -> bool:
    """Opt-in via env — behind nginx/Caddy on the same box the operator sets
    NOTESMCP_TRUST_PROXY_HEADERS=1 so XFF is consulted for the loopback check."""
    return os.environ.get(_TRUST_PROXY_ENV, "").strip().lower() in {"1", "true", "yes"}


def _trusted_proxy_peers() -> frozenset[str]:
    """Peer addresses allowed to speak for a client via X-Forwarded-For (may be empty)."""
    raw = os.environ.get(_TRUSTED_PROXIES_ENV, "")
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


def _require_auth() -> bool:
    """Production mode: every /api and /mcp call needs a key, loopback included."""
    return os.environ.get(_REQUIRE_AUTH_ENV, "").strip().lower() in {"1", "true", "yes"}


def _is_loopback_client(request: Request) -> bool:
    """Detect requests from the same host as the server."""
    return is_loopback_peer(request.client, request.headers)


def is_loopback_peer(client: object | None, headers: Mapping[str, str]) -> bool:
    """Shared loopback decision for HTTP requests and WebSocket upgrades.

    Trust decisions:
    - ``client is None`` is trusted ONLY when the ASGI scope type suggests
      a genuinely in-process shim (Starlette TestClient host = "testclient").
      Any other None (unusual proxy, custom transport) is treated as REMOTE
      so the API-key gate still applies — never blank-check the caller.
    - Behind a reverse proxy on the same box (nginx / Caddy / Traefik) the
      socket peer is always 127.0.0.1, which would falsely mark every remote
      request as loopback. Opt-in via NOTESMCP_TRUST_PROXY_HEADERS=1 so the
      middleware honours the RIGHT-most X-Forwarded-For entry — the value our
      immediate trusted proxy appended — as the true client IP. The left-most
      entry is attacker-controlled (any client can send X-Forwarded-For:
      127.0.0.1 before hitting the proxy), so trusting it would bypass the
      whole gate.
    """
    if client is None:
        # No socket peer info at all — most commonly a Starlette/Veloce
        # TestClient (in-process shim, Host header set to "testclient") but
        # potentially a misconfigured custom ASGI transport. Trust ONLY the
        # in-process test shim; anything else is treated as remote so the
        # API-key gate still fires — never blank-check a None-client caller.
        host_hdr = (headers.get("host") or "").split(":")[0].lower()
        return host_hdr == "testclient"
    host = getattr(client, "host", "") or ""
    forwarded = any(headers.get(name) for name in _FORWARDED_HEADERS)
    proxies = _trusted_proxy_peers()
    # Trust forwarded headers only from a configured proxy peer (NOTESMCP_TRUSTED_PROXIES) or,
    # for same-box setups, when NOTESMCP_TRUST_PROXY_HEADERS=1 and no peer list is set.
    trusted = host in proxies if proxies else _trust_proxy_headers()
    if forwarded and not trusted:
        # A proxy is in front of us but was not declared: the true client is unknown, so it
        # cannot be called local.
        return False
    if trusted:
        xff = headers.get(_XFF_HEADER, "")
        if forwarded and not xff:
            return False  # a proxy we cannot read the client address from
        if xff:
            # X-Forwarded-For: <client>, <proxy1>, ..., <proxyN>
            # Every proxy in the chain APPENDS the peer it saw. The right-most
            # entry is what our immediate proxy observed — the only value in
            # the header we can trust. The left-most entry is whatever the
            # original client sent, which is attacker-controlled.
            real = xff.rsplit(",", 1)[-1].strip()
            return real in _LOOPBACK_HOSTS
    return host in _LOOPBACK_HOSTS


def _extract_token(request: Request) -> str | None:
    """Pull the token from either accepted header. Empty values count as absent."""
    auth = request.headers.get(_BEARER_HEADER)
    if auth and auth.strip():
        return str(auth)
    x_key = request.headers.get(_X_API_KEY_HEADER)
    if x_key and x_key.strip():
        return str(x_key)
    return None


def _unauthenticated_allowed() -> bool:
    """Honour the deploy-time escape hatch documented in CHANGELOG."""
    return os.environ.get(_DISABLE_ENV, "").strip().lower() in {"1", "true", "yes"}


def build_api_key_gate(cache: UnifiedCache) -> Gate:
    """Construct middleware that gates ``/api/*`` and ``/mcp`` on a valid API key."""

    async def gate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        # Only gate /api/* and the streamable-HTTP MCP transport. Webhooks
        # are HMAC-signed at the route; SSE, settings, /static, /health,
        # dashboard pages are unaffected.
        if not _is_gated_path(path):
            return await call_next(request)

        # Loopback clients are trusted under the same trust model as the
        # MCP stdio process owner: the request came from the same host.
        # But: if the caller DID supply a token, bind it so downstream
        # identity-based features (agent_send, agent_recv) see the real
        # prefix instead of falling back to __local__.
        if _is_loopback_client(request) and not _require_auth():
            # CSRF gate: state-changing routes require the same-origin marker
            # or a JSON content-type. A cross-origin page in the browser can
            # POST form-encoded bodies without preflight — this closes that
            # by rejecting anything that isn't clearly same-origin.
            if request.method in _STATE_CHANGING_METHODS and _is_cross_origin_csrf(request):
                return JSONResponse(
                    {
                        "code": "csrf_blocked",
                        "message": (
                            "State-changing requests need either "
                            "'X-Requested-With: NotesMCP' or a JSON body "
                            "(Content-Type: application/json)."
                        ),
                    },
                    status_code=403,
                )
            token = _extract_token(request)
            actor = Actor(prefix="local", label="local", scope="admin")
            if token is not None:
                key = await verify(cache, token=token)
                if key is not None:
                    request.state.api_key_prefix = key.prefix
                    actor = Actor(prefix=key.prefix, label=key.label, scope=key.scope)
            with acting_as(actor):
                return await call_next(request)

        any_active = await has_any_active_key(cache)
        if not any_active:
            if _unauthenticated_allowed():
                with acting_as(Actor(prefix="anonymous", label="anonymous", scope="admin")):
                    return await call_next(request)
            return JSONResponse(
                {
                    "code": "no_api_keys",
                    "message": (
                        "No API keys minted. Visit /settings/security/api-keys "
                        "to create one, or set "
                        "NOTESMCP_ALLOW_UNAUTHENTICATED_API=1 for dev."
                    ),
                },
                status_code=401,
            )

        token = _extract_token(request)
        if token is None:
            return JSONResponse(
                {
                    "code": "missing_api_key",
                    "message": (
                        "Provide Authorization: Bearer nmcp_<prefix>.<secret> "
                        "or X-NotesMCP-API-Key header."
                    ),
                },
                status_code=401,
            )

        key = await verify(cache, token=token)
        if key is None:
            return JSONResponse(
                {"code": "invalid_api_key", "message": "Token is invalid or revoked."},
                status_code=401,
            )

        # Stash the verified key on request.state so downstream handlers can
        # audit which key did what without re-parsing the header.
        request.state.api_key_prefix = key.prefix
        with acting_as(Actor(prefix=key.prefix, label=key.label, scope=key.scope)):
            return await call_next(request)

    return gate


def rate_limit_key(request: Request) -> str | None:
    """Name the rate-limit bucket after the API key the gate verified.

    Reads only what the gate stamped after a successful ``verify()``, so an
    unverified token never names a bucket and no second lookup runs. ``None``
    lets ``RateLimitMiddleware`` fall back to its client-address key. Relies on
    Veloce running ``@app.middleware("http")`` functions (the gate) before
    ``Middleware`` classes (the limiter).
    """
    prefix = getattr(request.state, "api_key_prefix", None)
    return str(prefix) if prefix else None


__all__ = ["build_api_key_gate", "is_loopback_peer", "rate_limit_key"]
