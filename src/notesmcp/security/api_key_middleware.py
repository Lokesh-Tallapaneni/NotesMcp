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

import hashlib
import ipaddress
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Final

from veloce import Request, Response

from notesmcp.security.api_keys import has_any_active_key, key_actor, verify
from notesmcp.security.browser_guard import cross_site_refusal, host_refusal
from notesmcp.security.errors import error_response
from notesmcp.security.scope import Actor, acting_as
from notesmcp.security.trust import LOOPBACK_HOSTS, TrustPolicy, request_policy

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
# The generated API description lists every route and parameter; it is gated like the API itself.
_DOC_PATHS: Final[frozenset[str]] = frozenset({"/openapi.json", "/docs", "/redoc"})


def is_gated_path(path: str) -> bool:
    """True for the paths that need an API key (or loopback trust): API, MCP, metrics, docs."""
    return (
        path.startswith(_API_PREFIX)
        or path in {_MCP_EXACT, _METRICS_PATH}
        or path in _DOC_PATHS
        or path.startswith(_MCP_PREFIX)
    )


# Hosts considered "same process / same machine" for the trust model.
# `testclient` is Starlette/Veloce's in-process shim — safe to include here
# because `request.client.host` is the socket peer, not a resolvable hostname,
# so a real remote client cannot set it to the literal string "testclient".
_LOOPBACK_HOSTS: Final[frozenset[str]] = LOOPBACK_HOSTS
_BEARER_HEADER: Final[str] = "authorization"
_X_API_KEY_HEADER: Final[str] = "x-notesmcp-api-key"
_XFF_HEADER: Final[str] = "x-forwarded-for"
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


def _is_loopback_client(request: Request) -> bool:
    """Detect requests from the same host as the server."""
    return is_loopback_peer(request.client, request.headers, policy=request_policy(request))


def _is_loopback_ip(value: str) -> bool:
    try:
        return ipaddress.ip_address(value.strip("[]")).is_loopback
    except ValueError:
        return False


def is_loopback_peer(
    client: object | None, headers: Mapping[str, str], *, policy: TrustPolicy
) -> bool:
    """Shared loopback decision for HTTP requests and WebSocket upgrades.

    Trust decisions:
    - ``client is None`` is trusted ONLY when the ASGI scope type suggests
      a genuinely in-process shim (Starlette TestClient host = "testclient").
      Any other None (unusual proxy, custom transport) is treated as REMOTE
      so the API-key gate still applies — never blank-check the caller.
    - Behind a reverse proxy on the same box (nginx / Caddy / Traefik) the
      socket peer is always 127.0.0.1, which would falsely mark every remote
      request as loopback. Opt-in via ``policy`` (trust_proxy_headers) so the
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
    # Forwarded headers count only from a declared proxy peer, or (same-box flag) a loopback peer.
    trusted = policy.may_forward(host)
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
            # A header value is text anyone upstream wrote: only a loopback IP literal counts,
            # never a name such as "localhost" or the test client's "testclient".
            return _is_loopback_ip(real)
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


async def _dashboard_session_actor(request: Request) -> Actor | None:
    """The owner, when the request carries a valid Settings session cookie; otherwise None."""
    from notesmcp.security.middleware import has_valid_session

    if not await has_valid_session(request):
        return None
    return Actor(prefix="local", label="local", scope="admin", kind="person")


_AGENTS_NEED_SIGN_IN: Final = (
    "Agents run on this server and can run commands on this computer, so a call from here is not "
    "enough: sign in at /settings/login (master key or password), or send an API key."
)


async def _agents_present(request: Request) -> bool:
    from notesmcp.security.middleware import agents_present

    return await agents_present(request)


def _csrf_blocked() -> Response:
    return error_response(
        "csrf_blocked",
        "State-changing requests need either 'X-Requested-With: NotesMCP' "
        "or a JSON body (Content-Type: application/json).",
        403,
    )


# The open-API escape hatch acts as a reviewed agent: admin (sync, sources, keys) needs a key.
ANONYMOUS_ACTOR: Final = Actor(prefix="anonymous", label="anonymous", scope="write", kind="agent")
_WARNED_PEERS_MAX: Final = 1024


def keyless_mcp_actor(session_id: str | None) -> Actor:
    """A keyless MCP caller: a reviewed write-scope agent, one identity per MCP session."""
    # 128 bits: the prefix is shown to other agents, so it must not be matchable offline.
    tail = hashlib.sha256(session_id.encode()).hexdigest()[:32] if session_id else "anonymous"
    return Actor(prefix=f"mcp-{tail}", label="MCP session", scope="write", kind="agent")


async def _call_as(
    actor: Actor, request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Run the route as ``actor``."""
    with acting_as(actor):
        return await call_next(request)


def build_api_key_gate(cache: UnifiedCache) -> Gate:
    """Construct middleware that gates ``/api/*`` and ``/mcp`` on a valid API key."""
    warned_peers: set[str] = set()

    async def gate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        policy = request_policy(request)
        path = request.url.path
        # Only gate /api/* and the streamable-HTTP MCP transport. Webhooks
        # are HMAC-signed at the route; SSE, settings, /static, /health,
        # dashboard pages are unaffected.
        if not is_gated_path(path):
            return await call_next(request)

        # A browser signed in to Settings with the master key may use the dashboard's own calls:
        # a page cannot attach a key header, so the session cookie stands in for one. Only /api/
        # (never MCP), only when no key header is sent, and changes need the same-origin marker.
        if path.startswith(_API_PREFIX) and _extract_token(request) is None:
            session_actor = await _dashboard_session_actor(request)
            if session_actor is not None:
                if request.method in _STATE_CHANGING_METHODS and _is_cross_origin_csrf(request):
                    return _csrf_blocked()
                return await _call_as(session_actor, request, call_next)

        # A keyless loopback call to /api/* is the owner (dashboard, CLI); a keyless /mcp call
        # is an agent, reviewed like a keyless stdio session. A supplied token always wins.
        if _is_loopback_client(request) and not policy.require_auth:
            # CSRF gate: state-changing routes require the same-origin marker
            # or a JSON content-type. A cross-origin page in the browser can
            # POST form-encoded bodies without preflight — this closes that
            # by rejecting anything that isn't clearly same-origin.
            if request.method in _STATE_CHANGING_METHODS and _is_cross_origin_csrf(request):
                return _csrf_blocked()
            token = _extract_token(request)
            if token is None:
                # No key is presented, so the loopback trust alone is being used: a page in the
                # user's own browser must not be able to use it.
                reason = host_refusal(request.headers, allowed=policy.allowed_hosts)
                if reason is None and request.method in _STATE_CHANGING_METHODS:
                    reason = cross_site_refusal(request.headers)
                if reason is not None:
                    return error_response("browser_request_refused", reason, 403)
                if path.startswith(_API_PREFIX) and await _agents_present(request):
                    return error_response("session_required", _AGENTS_NEED_SIGN_IN, 401)
            actor = (
                Actor(prefix="local", label="local", scope="admin", kind="person")
                if path.startswith(_API_PREFIX)
                else keyless_mcp_actor(request.headers.get("mcp-session-id"))
            )
            if token is not None:
                key = await verify(cache, token=token)
                if key is None:
                    return error_response("invalid_api_key", "Token is invalid or revoked.", 401)
                request.state.api_key_prefix = key.prefix
                actor = await key_actor(cache, key)
            return await _call_as(actor, request, call_next)

        any_active = await has_any_active_key(cache)
        if not any_active:
            if policy.allow_unauthenticated:
                peer = str(getattr(request.client, "host", "") or "")
                if peer not in warned_peers and len(warned_peers) < _WARNED_PEERS_MAX:
                    warned_peers.add(peer)
                    logger.warning("unauthenticated_api_caller", extra={"peer": peer})
                # An MCP caller is named per session here too, so open dev mode never merges agents.
                actor = (
                    ANONYMOUS_ACTOR
                    if path.startswith(_API_PREFIX)
                    else keyless_mcp_actor(request.headers.get("mcp-session-id"))
                )
                return await _call_as(actor, request, call_next)
            return error_response(
                "no_api_keys",
                "No API keys minted. Visit /settings/security/api-keys to create one, or set "
                "NOTESMCP_ALLOW_UNAUTHENTICATED_API=1 for dev.",
                401,
            )

        token = _extract_token(request)
        if token is None:
            return error_response(
                "missing_api_key",
                "Provide Authorization: Bearer nmcp_<prefix>.<secret> "
                "or X-NotesMCP-API-Key header.",
                401,
            )

        key = await verify(cache, token=token)
        if key is None:
            return error_response("invalid_api_key", "Token is invalid or revoked.", 401)

        # Stash the verified key on request.state so downstream handlers can
        # audit which key did what without re-parsing the header.
        request.state.api_key_prefix = key.prefix
        return await _call_as(await key_actor(cache, key), request, call_next)

    return gate


async def rate_limit_key(request: Request) -> str | None:
    """Name the rate-limit bucket: verified API key, else signed-in session, else the client.

    The client bucket is split in two: requests the browser marks as coming from this app's own
    pages (``Sec-Fetch-Site: same-origin``) and everything else.

    The key prefix is read from what the gate stamped after a successful ``verify()``, so an
    unverified token never names a bucket. A session bucket is named by a digest of a cookie that
    verifies (never the cookie itself; a forged cookie gets no bucket of its own). Anything else is
    keyed by the client address resolved through ``TrustPolicy``, so visitors behind a proxy do
    not share the proxy's bucket. ``None`` lets ``RateLimitMiddleware`` use its own fallback.
    Relies on Veloce running ``@app.middleware("http")`` functions (the gate) before
    ``Middleware`` classes (the limiter).
    """
    from notesmcp.security.middleware import client_address

    prefix = getattr(request.state, "api_key_prefix", None)
    if prefix:
        return str(prefix)
    session_id = await _session_bucket(request)
    if session_id:
        return session_id
    address = client_address(request)
    if not address:
        return None
    # A browser marks requests from this app's own pages (scripts cannot be made to send it from a
    # page on another site), so a tab here and a script on the same computer get separate buckets.
    # A script that sends the header on purpose only moves itself to the other, equal-sized bucket.
    if request.headers.get("sec-fetch-site") == "same-origin":
        return f"page:{address}"
    return f"ip:{address}"


async def _session_bucket(request: Request) -> str | None:
    from notesmcp.security.session import COOKIE_NAME

    if await _dashboard_session_actor(request) is None:
        return None
    cookie = request.cookies.get(COOKIE_NAME) or ""
    return "session:" + hashlib.sha256(cookie.encode("utf-8")).hexdigest()[:24]


__all__ = ["build_api_key_gate", "is_gated_path", "is_loopback_peer", "rate_limit_key"]
