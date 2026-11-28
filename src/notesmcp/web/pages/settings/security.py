"""Settings login/logout, security config, and shared session helpers.

Owns the module-level primitives every other settings sub-module depends on:
the ``require_master_session`` decorator (which also enforces CSRF), the
``_current_master_key`` resolver, the ``_safe_next_path`` open-redirect
guard, the login-throttle bookkeeping (N-022), and ``current_csrf_token``
for template rendering.
"""

from __future__ import annotations

import hmac
import logging
from typing import Any, ClassVar
from urllib.parse import quote

from veloce import (
    APIRouter,
    JSONResponse,
    Middleware,
    RedirectResponse,
    Request,
    Response,
)

from notesmcp.security.middleware import (
    has_valid_session,
    is_https_request,
    resolve_master_key,
    session_epoch,
)
from notesmcp.security.password import verify_password
from notesmcp.security.scope import current_actor
from notesmcp.security.session import (
    COOKIE_NAME,
    CSRF_FIELD,
    CSRF_HEADER,
    REMEMBER_MAX_AGE,
    csrf_token,
    issue,
    verify,
    verify_csrf,
)
from notesmcp.security.trust import LOOPBACK_HOSTS, TrustPolicy
from notesmcp.web import state as app_state

logger = logging.getLogger(__name__)


# --- login throttling (N-022) ----------------------------------------------
# Loopback callers (the normal single-user deployment) are never throttled.
# For non-loopback clients, failed passphrase attempts back off exponentially
# per client IP: after each failure the IP must wait 2^(n-1) seconds (capped)
# before another attempt is evaluated. In-process state matches the app's
# documented single-process deployment model. Successful login clears the
# counter.
_LOGIN_BACKOFF_BASE_SECS = 1.0
_LOGIN_BACKOFF_CAP_SECS = 60.0
_LOGIN_FAILURES: dict[str, tuple[int, float]] = {}
_LOGIN_FAILURES_MAX = 1024


async def _login_client_ip(request: Request) -> str:
    """The address the sign-in backoff is counted against.

    Resolved through the same trust policy as the API gate (declared proxies, the same-box flag,
    or the Access control toggle), so behind a proxy each visitor has their own counter instead
    of all sharing the proxy's address.
    """
    from notesmcp.security.middleware import _client_ip

    store = app_state.settings_store(request)
    trust_proxy = bool(store is not None and (await store.snapshot()).trust_proxy_headers)
    return _client_ip(request, trust_proxy=trust_proxy)


def _login_is_loopback(request: Request) -> bool:
    """True only for a caller on this machine that did not come through a proxy.

    A request a proxy forwarded is never exempt, even when the proxy sits on this machine or sent
    no client address: its real sender is somebody else. No peer at all is not exempt either.
    """
    from notesmcp.security.api_key_middleware import _FORWARDED_HEADERS
    from notesmcp.security.middleware import peer_host

    peer = peer_host(request)
    if peer not in LOOPBACK_HOSTS or TrustPolicy.from_env().may_forward(peer):
        return False
    return not any(request.headers.get(name) for name in _FORWARDED_HEADERS)


def _login_retry_after(ip: str, now: float) -> float:
    """Seconds the caller must still wait, or 0.0 when an attempt is allowed."""
    entry = _LOGIN_FAILURES.get(ip)
    if entry is None:
        return 0.0
    failures, last_at = entry
    wait = min(_LOGIN_BACKOFF_BASE_SECS * (2 ** (failures - 1)), _LOGIN_BACKOFF_CAP_SECS)
    remaining = (last_at + wait) - now
    return remaining if remaining > 0 else 0.0


def _login_record_failure(ip: str, now: float) -> None:
    failures, _ = _LOGIN_FAILURES.get(ip, (0, 0.0))
    _LOGIN_FAILURES[ip] = (failures + 1, now)
    if len(_LOGIN_FAILURES) > _LOGIN_FAILURES_MAX:
        # Bound memory: drop the oldest half by last-attempt time.
        for stale_ip, _ in sorted(_LOGIN_FAILURES.items(), key=lambda kv: kv[1][1])[
            : _LOGIN_FAILURES_MAX // 2
        ]:
            _LOGIN_FAILURES.pop(stale_ip, None)


def _login_clear(ip: str) -> None:
    _LOGIN_FAILURES.pop(ip, None)


def _cookie_secure(request: Request) -> bool:
    """Secure flag for the session cookie (``NOTESMCP_COOKIE_SECURE``: auto, on or off)."""
    mode = app_state.app_settings(request.app).cookie_secure
    if mode == "auto":
        return is_https_request(request)
    return mode == "on"


def _safe_next_path(raw: Any, *, default: str = "/settings") -> str:
    """Constrain a ``next`` redirect target to local paths.

    Rejects anything that could route the browser off-site after login:
    schemes, protocol-relative URLs (``//evil``), backslash splits Windows
    treats as ``/``, and CR/LF that could split the response. Returns
    ``default`` for anything that fails the check.
    """
    if not isinstance(raw, str):
        return default
    candidate = raw.strip()
    if not candidate.startswith("/"):
        return default
    if candidate.startswith("//") or candidate.startswith("/\\"):
        return default
    # CR/LF/NUL split the HTTP response; U+2028/U+2029 are JS line terminators
    # some contexts treat the same way. Reject defensively.
    if any(c in candidate for c in ("\r", "\n", "\x00", "\u2028", "\u2029")):
        return default
    return candidate


def _current_master_key(request: Request) -> str:
    """Resolve the active master key (shared logic with the gating middleware)."""
    return resolve_master_key(request)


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
    return csrf_token(request.cookies.get(COOKIE_NAME), master_key=_current_master_key(request))


def _admin_key_refusal() -> Response | None:
    """None when the key the API gate verified is an admin key; otherwise the 403."""
    actor = current_actor()
    actual = actor.scope if actor is not None else "none"
    if actual == "admin":
        return None
    return JSONResponse(
        {
            "code": "insufficient_scope",
            "message": f"this key has scope '{actual}' but settings need 'admin'",
            "details": {"needed": "admin", "actual": actual},
        },
        status_code=403,
    )


class SettingsAuthMiddleware(Middleware):
    """Session + CSRF gate for every ``/settings/*`` route.

    Replaces the per-handler ``@require_master_session`` decorator that used
    to guard 9 individual handlers. The rule is uniform — "everything under
    /settings/* except login/logout needs a valid session, and every
    state-changing method under that scope needs a matching CSRF token" — so
    it lives in one middleware instead of being reasserted per route.

    Non-``/settings`` paths early-exit in O(1). Public settings paths
    (``/settings/login``, ``/settings/logout``) are exempt because they have
    no session yet (login) or must always work (logout).
    """

    # "/api/v1/settings/me" is the owner's own name (a preference, not an admin setting): any key
    # with the right scope may read or change it, like every other API route. A browser session
    # still needs the CSRF token there (``_csrf_for_cookie``), as on every other settings route.
    _OWNER_NAME_PATH = "/api/v1/settings/me"
    _EXEMPT_PATHS: ClassVar[frozenset[str]] = frozenset({"/settings/login", "/settings/logout"})
    _STATE_CHANGING: ClassVar[frozenset[str]] = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    async def process_request(self, request: Request) -> Response | None:
        path = request.url.path
        if not path.startswith(("/settings", "/api/v1/settings")):
            return None
        if path == self._OWNER_NAME_PATH:
            return await self._csrf_for_cookie(request)
        if path in self._EXEMPT_PATHS:
            return None
        if getattr(request.state, "api_key_prefix", None):
            # A verified key header cannot be sent by a cross-site page, so no CSRF token.
            return _admin_key_refusal()
        mk = _current_master_key(request)
        cookie = request.cookies.get(COOKIE_NAME)
        if not await has_valid_session(request):
            if path.startswith("/api/"):
                return JSONResponse(
                    {
                        "code": "session_required",
                        "message": (
                            "Sign in to Settings with the master key, or send an admin API key."
                        ),
                    },
                    status_code=401,
                )
            return RedirectResponse(
                url=f"/settings/login?next={quote(path)}",
                status_code=303,
            )
        if request.method in self._STATE_CHANGING:
            presented = await _presented_csrf_token(request)
            if not verify_csrf(presented, cookie, master_key=mk):
                return JSONResponse(
                    {"code": "csrf_failed", "message": "missing or invalid CSRF token"},
                    status_code=403,
                )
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
        if verify_csrf(presented, cookie, master_key=_current_master_key(request)):
            return None
        return JSONResponse(
            {"code": "csrf_failed", "message": "missing or invalid CSRF token"}, status_code=403
        )


SIGNED_IN_HINT = "nm_signed_in"


async def start_session(
    request: Request, resp: Response, master_key: str, *, remember: bool
) -> None:
    """Sign the caller in: the signed session cookie plus the UI hint cookie."""
    max_age = REMEMBER_MAX_AGE if remember else 24 * 3600
    resp.set_cookie(
        COOKIE_NAME,
        issue(master_key=master_key, epoch=await session_epoch(request), remember=remember),
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(request),
        max_age=max_age,
    )
    # A hint for the shell (show the account row); it carries no authority.
    resp.set_cookie(
        SIGNED_IN_HINT, "1", samesite="lax", secure=_cookie_secure(request), max_age=max_age
    )


router = APIRouter(tags=["settings", "security"])


def settings_error(request: Request, msg: str, *, status_code: int = 400) -> Response:
    """Render the shared settings/_error.html panel.

    One helper for every settings sub-module — was duplicated as a closure in
    every ``register()`` before the APIRouter split. Import as
    ``from notesmcp.web.pages.settings.security import settings_error``.
    """
    resp: Response = app_state.templates(request).TemplateResponse(
        "settings/_error.html",
        {"request": request, "error": msg},
        status_code=status_code,
    )
    return resp


# Underscore alias kept for the in-module handlers below; new callers use
# the public `settings_error` name.
_error = settings_error


def _key_file_hint(request: Request) -> str:
    """The master key file path, for a caller on this machine only."""
    if not _login_is_loopback(request):
        return ""
    return str(getattr(app_state.master_key(request), "path", "") or "")


@router.get("/settings/login", exclude_middleware=["ratelimit"])
async def login_get(request: Request) -> Any:
    next_path = _safe_next_path(request.query_params.get("next"))
    store = app_state.settings_store(request)
    return app_state.templates(request).TemplateResponse(
        "settings/login.html",
        {
            "request": request,
            "next_path": next_path,
            "error": None,
            "signed_out": request.query_params.get("signed_out") == "1",
            "password_set": store is not None and await store.password_hash() is not None,
            "key_file": _key_file_hint(request),
        },
    )


@router.post("/settings/login")
async def login_post(request: Request) -> Any:
    import time as _time

    templates = app_state.templates(request)
    form = await request.form()
    attempted = form.get("passphrase", "")
    next_path = _safe_next_path(form.get("next"))
    ip = await _login_client_ip(request)
    throttled_client = not _login_is_loopback(request)
    store = app_state.settings_store(request)
    password_hash = await store.password_hash() if store is not None else None
    if throttled_client:
        remaining = _login_retry_after(ip, _time.monotonic())
        if remaining > 0:
            logger.warning("login_throttled", extra={"ip": ip, "retry_after": remaining})
            return templates.TemplateResponse(
                "settings/login.html",
                {
                    "request": request,
                    "next_path": next_path,
                    "error": "Too many attempts — try again shortly.",
                    "password_set": password_hash is not None,
                    "key_file": "",
                },
                status_code=429,
                headers={"Retry-After": str(int(remaining) + 1)},
            )
    mk = _current_master_key(request)
    # With a sign-in password set, that is the only secret the page takes; until then, the master
    # key. Both checks are constant-time so the field leaks nothing per character.
    if password_hash is not None:
        accepted = bool(mk) and verify_password(attempted or "", password_hash)
    else:
        accepted = bool(mk) and hmac.compare_digest(
            (attempted or "").encode("utf-8"), (mk or "").encode("utf-8")
        )
    if not accepted:
        if throttled_client:
            _login_record_failure(ip, _time.monotonic())
        return templates.TemplateResponse(
            "settings/login.html",
            {
                "request": request,
                "next_path": next_path,
                "error": "Invalid password."
                if password_hash is not None
                else "Invalid master key.",
                "password_set": password_hash is not None,
                "key_file": _key_file_hint(request),
            },
            status_code=401,
        )
    if throttled_client:
        _login_clear(ip)
    resp = RedirectResponse(url=next_path, status_code=303)
    await start_session(request, resp, mk, remember=form.get("remember") == "1")
    return resp


@router.post("/settings/logout")
async def logout_post(request: Request) -> Any:
    """Sign out this browser only: its session stops working, even as a copied cookie.

    Other browsers stay signed in; "Sign out everywhere" is the separate emergency action
    (``POST /api/v1/settings/sessions/revoke``)."""
    cookie = request.cookies.get(COOKIE_NAME)
    store = app_state.settings_store(request)
    if cookie and store is not None:
        snap = await store.snapshot()
        # Only a cookie this server signed is recorded: anything else is not a session, and storing
        # it would let a visitor fill the settings table with rows that never expire.
        if verify(
            cookie,
            master_key=_current_master_key(request),
            epoch=snap.session_epoch,
            signed_out=snap.signed_out_sessions,
        ):
            await store.sign_out_session(cookie)  # a copy of this cookie stops working too
    resp = RedirectResponse(url="/settings/login?signed_out=1", status_code=303)
    resp.delete_cookie(COOKIE_NAME)
    resp.delete_cookie(SIGNED_IN_HINT)
    return resp


@router.get("/settings/security")
async def security_get(request: Request) -> Any:
    """The old Access control page now lives in the Settings shell."""
    return RedirectResponse(url="/settings?tab=access", status_code=303)


__all__ = [
    "SettingsAuthMiddleware",
    "_current_master_key",
    "_safe_next_path",
    "current_csrf_token",
    "router",
    "settings_error",
]
