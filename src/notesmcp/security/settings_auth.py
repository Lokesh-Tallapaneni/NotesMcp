"""Settings sign-in protection: the session + CSRF gate, CSRF helpers and sign-in backoff."""

from __future__ import annotations

import math
from typing import ClassVar
from urllib.parse import quote

from veloce import Middleware, RedirectResponse, Request, Response

from notesmcp.core.paths import API_PREFIX
from notesmcp.security.api_key_middleware import _FORWARDED_HEADERS
from notesmcp.security.errors import error_response
from notesmcp.security.middleware import (
    _settings_store,
    client_ip,
    has_valid_session,
    peer_host,
    resolve_master_key,
)
from notesmcp.security.scope import current_actor
from notesmcp.security.session import COOKIE_NAME, CSRF_FIELD, CSRF_HEADER, csrf_token, verify_csrf
from notesmcp.security.trust import LOOPBACK_HOSTS, request_policy

# Failed sign-ins from a non-loopback address back off exponentially per address (in-process
# state, matching the single-process deployment); a successful sign-in clears the counter.
LOGIN_BACKOFF_BASE_SECS = 1.0
LOGIN_BACKOFF_CAP_SECS = 60.0
# Doublings until the wait reaches its cap; more would only overflow a float (about 1,025
# failures in, every sign-in from that address then failed, the right passphrase included).
_DOUBLINGS_TO_CAP = math.ceil(math.log2(LOGIN_BACKOFF_CAP_SECS / LOGIN_BACKOFF_BASE_SECS))
_LOGIN_FAILURES: dict[str, tuple[int, float]] = {}
_LOGIN_FAILURES_MAX = 1024


async def login_client_ip(request: Request) -> str:
    """The address the sign-in backoff is counted against.

    Resolved through the same trust policy as the API gate (declared proxies, the same-box flag,
    or the Access control toggle), so behind a proxy each visitor has their own counter instead
    of all sharing the proxy's address.
    """
    store = _settings_store(request)
    trust_proxy = bool(store is not None and (await store.snapshot()).trust_proxy_headers)
    return client_ip(request, trust_proxy=trust_proxy)


def login_is_loopback(request: Request) -> bool:
    """True only for a caller on this machine that did not come through a proxy.

    A request a proxy forwarded is never exempt, even when the proxy sits on this machine or sent
    no client address: its real sender is somebody else. No peer at all is not exempt either.
    """
    peer = peer_host(request)
    if peer not in LOOPBACK_HOSTS or request_policy(request).may_forward(peer):
        return False
    return not any(request.headers.get(name) for name in _FORWARDED_HEADERS)


def login_retry_after(ip: str, now: float) -> float:
    """Seconds the caller must still wait, or 0.0 when an attempt is allowed."""
    entry = _LOGIN_FAILURES.get(ip)
    if entry is None:
        return 0.0
    failures, last_at = entry
    doublings = min(failures - 1, _DOUBLINGS_TO_CAP)
    wait = min(LOGIN_BACKOFF_BASE_SECS * (2**doublings), LOGIN_BACKOFF_CAP_SECS)
    remaining = (last_at + wait) - now
    return remaining if remaining > 0 else 0.0


def record_login_failure(ip: str, now: float) -> None:
    failures, _ = _LOGIN_FAILURES.get(ip, (0, 0.0))
    _LOGIN_FAILURES[ip] = (failures + 1, now)
    if len(_LOGIN_FAILURES) > _LOGIN_FAILURES_MAX:
        # Bound memory: drop the oldest half by last-attempt time.
        for stale_ip, _ in sorted(_LOGIN_FAILURES.items(), key=lambda kv: kv[1][1])[
            : _LOGIN_FAILURES_MAX // 2
        ]:
            _LOGIN_FAILURES.pop(stale_ip, None)


def clear_login_failures(ip: str) -> None:
    _LOGIN_FAILURES.pop(ip, None)


async def _presented_csrf_token(request: Request) -> str | None:
    """Pull the CSRF token from the form body or the header."""
    header: str | None = request.headers.get(CSRF_HEADER)
    if header:
        return header
    form = await request.form()
    value = form.get(CSRF_FIELD)
    return value if isinstance(value, str) else None


def current_csrf_token(request: Request) -> str:
    """Token to embed in forms rendered for the current session (or "")."""
    return csrf_token(request.cookies.get(COOKIE_NAME), master_key=resolve_master_key(request))


def _admin_key_refusal() -> Response | None:
    """None when the key the API gate verified is an admin key; otherwise the 403."""
    actor = current_actor()
    actual = actor.scope if actor is not None else "none"
    if actual == "admin":
        return None
    return error_response(
        "insufficient_scope",
        f"this key has scope '{actual}' but settings need 'admin'",
        403,
        details={"needed": "admin", "actual": actual},
    )


class SettingsAuthMiddleware(Middleware):
    """Session + CSRF gate for every ``/settings/*`` and ``/api/v1/settings/*`` route, and for the
    admin resources that live at their own domain's path: API keys, outbound webhooks and a
    source's stored credentials.

    Everything there except login/logout needs a valid session (or an admin key), and every
    state-changing method also needs a matching CSRF token. Other paths exit at once.
    """

    _GUARDED_PREFIXES: ClassVar[tuple[str, ...]] = (
        "/settings",
        f"{API_PREFIX}/settings",
        f"{API_PREFIX}/api-keys",
        f"{API_PREFIX}/webhooks/outbound",
    )

    # The owner's name, palette and phone bar are preferences, not admin settings, and any key may
    # end itself: any key with the right scope may use them, like every other API route. A browser
    # session still needs the CSRF token there (``_csrf_for_cookie``), as on every settings route.
    _PREFERENCE_PATHS: ClassVar[frozenset[str]] = frozenset(
        {
            f"{API_PREFIX}/settings/me",
            f"{API_PREFIX}/settings/appearance",
            f"{API_PREFIX}/settings/phone-tabs",
            f"{API_PREFIX}/api-keys/current",
        }
    )
    _EXEMPT_PATHS: ClassVar[frozenset[str]] = frozenset(
        {"/settings/login", "/settings/login/phone", "/settings/logout"}
    )
    _STATE_CHANGING: ClassVar[frozenset[str]] = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    # Who is connected is part of the Agents page, read with an admin key like any agents route.
    _UNGUARDED_PATHS: ClassVar[frozenset[str]] = frozenset({f"{API_PREFIX}/api-keys/connected"})

    @classmethod
    def guards(cls, path: str) -> bool:
        """Whether ``path`` is behind this gate (``/sources/{name}/credentials`` included)."""
        if path in cls._UNGUARDED_PATHS:
            return False
        if path.startswith(cls._GUARDED_PREFIXES):
            return True
        return path.startswith(f"{API_PREFIX}/sources/") and path.endswith("/credentials")

    async def process_request(self, request: Request) -> Response | None:
        path = request.url.path
        if not self.guards(path):
            return None
        if path in self._PREFERENCE_PATHS:
            return await self._csrf_for_cookie(request)
        if path in self._EXEMPT_PATHS:
            return None
        if getattr(request.state, "api_key_prefix", None):
            # A verified key header cannot be sent by a cross-site page, so no CSRF token.
            return _admin_key_refusal()
        mk = resolve_master_key(request)
        cookie = request.cookies.get(COOKIE_NAME)
        if not await has_valid_session(request):
            if path.startswith("/api/"):
                return error_response(
                    "session_required",
                    "Sign in to Settings with the master key, or send an admin API key.",
                    401,
                )
            return RedirectResponse(
                url=f"/settings/login?next={quote(path)}",
                status_code=303,
            )
        if request.method in self._STATE_CHANGING:
            presented = await _presented_csrf_token(request)
            if not verify_csrf(presented, cookie, master_key=mk):
                return error_response("csrf_failed", "missing or invalid CSRF token", 403)
        return None

    async def _csrf_for_cookie(self, request: Request) -> Response | None:
        """Ask for the CSRF token when a browser session cookie, not a key, makes the change."""
        if request.method not in self._STATE_CHANGING:
            return None
        if getattr(request.state, "api_key_prefix", None):
            return None  # a key header cannot be sent by a cross-site page
        cookie = request.cookies.get(COOKIE_NAME)
        if not cookie:
            return None  # nothing for a forged request to ride on; the API gate decides
        presented = await _presented_csrf_token(request)
        if verify_csrf(presented, cookie, master_key=resolve_master_key(request)):
            return None
        return error_response("csrf_failed", "missing or invalid CSRF token", 403)


__all__ = [
    "LOGIN_BACKOFF_CAP_SECS",
    "SettingsAuthMiddleware",
    "clear_login_failures",
    "current_csrf_token",
    "login_client_ip",
    "login_is_loopback",
    "login_retry_after",
    "record_login_failure",
]
