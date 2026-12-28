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
``Authorization``. On ``/mcp`` a Bearer value that is not a key is an app's OAuth token
(``security.oauth``), which acts as the agent key made when the owner approved that app.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Final

from veloce import Request, Response

from notesmcp.security.api_keys import APIKey, has_any_active_key, key_actor, parse_token, verify
from notesmcp.security.browser_guard import cross_site_refusal, host_refusal
from notesmcp.security.errors import error_response
from notesmcp.security.oauth import OAuthAddress, verify_access_token
from notesmcp.security.request_context import agents_present, client_address, has_valid_session
from notesmcp.security.scope import Actor, acting_as
from notesmcp.security.trust import request_policy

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


_BEARER_HEADER: Final[str] = "authorization"
_X_API_KEY_HEADER: Final[str] = "x-notesmcp-api-key"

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
    return request_policy(request).is_local(request.client, request.headers)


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

    if not await has_valid_session(request):
        return None
    return Actor(prefix="local", label="local", scope="admin", kind="person")


_AGENTS_NEED_SIGN_IN: Final = (
    "Agents run on this server and can run commands on this computer, so a call from here is not "
    "enough: sign in at /settings/login (master key or password), or send an API key."
)


async def _agents_present(request: Request) -> bool:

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


def _oauth_for(request: Request) -> OAuthAddress | None:
    """Where an app signs in, on the MCP transport only and only while OAuth is on."""
    path = request.url.path
    if path != _MCP_EXACT and not path.startswith(_MCP_PREFIX):
        return None
    app_state = getattr(getattr(request, "app", None), "state", None)
    address = getattr(app_state, "oauth_address", None)
    return address if isinstance(address, OAuthAddress) else None


async def _key_for(cache: UnifiedCache, request: Request, token: str) -> APIKey | None:
    """The key a presented token acts as: an API key itself, or on /mcp the key of an OAuth app."""
    address = _oauth_for(request)
    if address is None or parse_token(token) is not None:
        return await verify(cache, token=token)
    scheme, _, value = token.strip().partition(" ")
    bearer = value.strip() if scheme.lower() == "bearer" else ""
    return await verify_access_token(cache, token=bearer, address=address) if bearer else None


def _unauthorized(request: Request, code: str, message: str) -> Response:
    """A 401 that, on /mcp with OAuth on, tells the client where its owner can sign in."""
    response = error_response(code, message, 401)
    address = _oauth_for(request)
    if address is not None:
        response.headers["WWW-Authenticate"] = f'Bearer resource_metadata="{address.metadata_url}"'
    return response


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
                key = await _key_for(cache, request, token)
                if key is None:
                    return _unauthorized(request, "invalid_api_key", "Token is invalid or revoked.")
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
            return _unauthorized(
                request,
                "no_api_keys",
                "No API keys minted. Visit /settings/security/api-keys to create one, or set "
                "NOTESMCP_ALLOW_UNAUTHENTICATED_API=1 for dev.",
            )

        token = _extract_token(request)
        if token is None:
            return _unauthorized(
                request,
                "missing_api_key",
                "Provide Authorization: Bearer nmcp_<prefix>.<secret> "
                "or X-NotesMCP-API-Key header.",
            )

        key = await _key_for(cache, request, token)
        if key is None:
            return _unauthorized(request, "invalid_api_key", "Token is invalid or revoked.")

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


__all__ = ["build_api_key_gate", "is_gated_path", "rate_limit_key"]
