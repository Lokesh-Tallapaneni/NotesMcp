"""Settings sign-in and sign-out pages, the ``next`` redirect guard and the error panel.

The session + CSRF gate and the sign-in backoff live in ``notesmcp.security.settings_auth``.
"""

from __future__ import annotations

import hmac
import logging
from typing import Any

from veloce import APIRouter, RedirectResponse, Request, Response

from notesmcp.security.middleware import is_https_request, resolve_master_key, session_epoch
from notesmcp.security.password import verify_password
from notesmcp.security.session import COOKIE_NAME, REMEMBER_MAX_AGE, issue, verify
from notesmcp.security.settings_auth import (
    clear_login_failures,
    login_client_ip,
    login_is_loopback,
    login_retry_after,
    record_login_failure,
)
from notesmcp.web import state as app_state

logger = logging.getLogger(__name__)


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
        },
    )


@router.post("/settings/login")
async def login_post(request: Request) -> Any:
    import time as _time

    templates = app_state.templates(request)
    form = await request.form()
    attempted = form.get("passphrase", "")
    next_path = _safe_next_path(form.get("next"))
    ip = await login_client_ip(request)
    throttled_client = not login_is_loopback(request)
    store = app_state.settings_store(request)
    password_hash = await store.password_hash() if store is not None else None
    if throttled_client:
        remaining = login_retry_after(ip, _time.monotonic())
        if remaining > 0:
            logger.warning("login_throttled", extra={"ip": ip, "retry_after": remaining})
            return templates.TemplateResponse(
                "settings/login.html",
                {
                    "request": request,
                    "next_path": next_path,
                    "error": "Too many attempts — try again shortly.",
                    "password_set": password_hash is not None,
                },
                status_code=429,
                headers={"Retry-After": str(int(remaining) + 1)},
            )
    mk = resolve_master_key(request)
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
            record_login_failure(ip, _time.monotonic())
        return templates.TemplateResponse(
            "settings/login.html",
            {
                "request": request,
                "next_path": next_path,
                "error": "Invalid password."
                if password_hash is not None
                else "Invalid master key.",
                "password_set": password_hash is not None,
            },
            status_code=401,
        )
    if throttled_client:
        clear_login_failures(ip)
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
            master_key=resolve_master_key(request),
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
    "_safe_next_path",
    "router",
    "settings_error",
    "start_session",
]
