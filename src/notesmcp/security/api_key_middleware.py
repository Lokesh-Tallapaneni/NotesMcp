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
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Final

from veloce import JSONResponse, Request, Response

from notesmcp.security.api_keys import has_any_active_key, verify

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

_API_PREFIX: Final[str] = "/api/"
# The streamable-HTTP MCP transport is mounted at /mcp (exact path, plus
# /mcp/anything for any sub-routes the transport adds). Gated under the same
# trust model as /api/* — any non-loopback caller needs a valid token.
_MCP_EXACT: Final[str] = "/mcp"
_MCP_PREFIX: Final[str] = "/mcp/"


def _is_gated_path(path: str) -> bool:
    return path.startswith(_API_PREFIX) or path == _MCP_EXACT or path.startswith(_MCP_PREFIX)


# Hosts considered "same process / same machine" for the trust model.
# "testclient" is what Starlette/Veloce TestClient sets — those requests are
# in-process and unreachable from outside the Python process.
_LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
_BEARER_HEADER: Final[str] = "authorization"
_X_API_KEY_HEADER: Final[str] = "x-notesmcp-api-key"
_DISABLE_ENV: Final[str] = "NOTESMCP_ALLOW_UNAUTHENTICATED_API"

Gate = Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]


def _is_loopback_client(request: Request) -> bool:
    """Detect requests from the same host as the server (process-owner trust).

    Veloce's ``TestClient`` runs in-process and may set ``request.client``
    to None (no real socket). That case is also treated as loopback under
    the same process-owner trust model — it isn't reachable from outside
    the Python process.
    """
    client = request.client
    if client is None:
        return True
    host = getattr(client, "host", "") or ""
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
        if _is_loopback_client(request):
            token = _extract_token(request)
            if token is not None:
                key = await verify(cache, token=token)
                if key is not None:
                    request.state.api_key_prefix = key.prefix
            return await call_next(request)

        any_active = await has_any_active_key(cache)
        if not any_active:
            if _unauthenticated_allowed():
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
        return await call_next(request)

    return gate


__all__ = ["build_api_key_gate"]
