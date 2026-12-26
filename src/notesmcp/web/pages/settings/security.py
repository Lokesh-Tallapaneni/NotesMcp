"""Settings sign-in and sign-out pages, the ``next`` redirect guard and the error panel.

The session + CSRF gate and the sign-in backoff live in ``notesmcp.security.settings_auth``.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
from typing import Any

from veloce import APIRouter, JSONResponse, RedirectResponse, Request, Response

from notesmcp.security.errors import error_response
from notesmcp.security.middleware import is_https_request
from notesmcp.security.password import verify_password
from notesmcp.security.request_context import resolve_master_key, session_epoch
from notesmcp.security.session import COOKIE_NAME, REMEMBER_MAX_AGE, issue, verify
from notesmcp.security.settings_auth import (
    clear_login_failures,
    login_client_ip,
    login_is_loopback,
    login_retry_after,
    record_login_failure,
)
from notesmcp.services import connect_phone, two_step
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
            "expired": request.query_params.get("expired") == "1",
            "password_set": store is not None and await store.password_hash() is not None,
            "agents_here": await _agents_here(request),
        },
    )


async def _agents_here(request: Request) -> bool:
    """On this computer with agents set up: the page says why it asks, since it used not to."""
    store = app_state.settings_store(request)
    return (
        login_is_loopback(request) and store is not None and (await store.snapshot()).agents_present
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
                    "agents_here": await _agents_here(request),
                },
                status_code=429,
                headers={"Retry-After": str(int(remaining) + 1)},
            )
    mk = resolve_master_key(request)
    if form.get("step") == "code":
        return await _check_code(request, form, ip=ip, throttled=throttled_client, mk=mk)
    # With a sign-in password set, that is the only secret the page takes; until then, the master
    # key. Both checks are constant-time so the field leaks nothing per character.
    if password_hash is not None:
        accepted = bool(mk) and await asyncio.to_thread(
            verify_password, attempted or "", password_hash
        )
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
                "agents_here": await _agents_here(request),
            },
            status_code=401,
        )
    remember = form.get("remember") == "1"
    if await two_step.is_two_step_on(app_state.service(request.app), mk):
        token = app_state.pending_sign_ins(request.app).add(
            remember=remember,
            next_path=next_path,
            now=_time.monotonic(),
            epoch=await session_epoch(request),
        )
        return templates.TemplateResponse(
            "settings/login_code.html", {"request": request, "token": token, "error": None}
        )
    if throttled_client:
        clear_login_failures(ip)
    resp = RedirectResponse(url=next_path, status_code=303)
    await start_session(request, resp, mk, remember=remember)
    return resp


async def _check_code(
    request: Request, form: Any, *, ip: str, throttled: bool, mk: str | None
) -> Any:
    """The second step: a code from the authenticator app, or a recovery code."""
    import time as _time

    templates = app_state.templates(request)
    pending = app_state.pending_sign_ins(request.app)
    token = str(form.get("token", ""))
    waiting = pending.get(token, _time.monotonic())
    if waiting is None or not mk:
        return RedirectResponse(url="/settings/login?expired=1", status_code=303)
    if waiting.epoch != await session_epoch(request):
        # The password changed (or every browser was signed out) after it was typed.
        pending.finish(token)
        return RedirectResponse(url="/settings/login?expired=1", status_code=303)
    agg = app_state.service(request.app)
    if not await two_step.check_sign_in_code(agg, mk, str(form.get("code", ""))):
        if throttled:
            record_login_failure(ip, _time.monotonic())
        if not pending.failed(token):
            return RedirectResponse(url="/settings/login?expired=1", status_code=303)
        return templates.TemplateResponse(
            "settings/login_code.html",
            {"request": request, "token": token, "error": "That code does not match."},
            status_code=401,
        )
    pending.finish(token)
    if throttled:
        clear_login_failures(ip)
    resp = RedirectResponse(url=waiting.next_path, status_code=303)
    await start_session(request, resp, mk, remember=waiting.remember)
    return resp


def _invalid(field: str, reason: str) -> Response:
    """A malformed phone sign-in, in the same ``validation`` shape every route answers."""
    return error_response(
        "validation", f"{field}: {reason}", 422, details={"field": field, "reason": reason}
    )


@router.post("/settings/login/phone")
async def phone_sign_in(request: Request) -> Response:
    """The app's Sign in with password: the password and a sign-in code give the phone a key.

    Only with a password and sign-in codes both set up, so a password alone never makes a key.
    One answer for a wrong password or a wrong code, so a guess learns nothing about either.
    """
    import time as _time

    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return _invalid("request", "send password and code as text")
    for field in ("password", "code"):
        if not isinstance(body.get(field), str):
            return _invalid(field, "is text")
    admin = body.get("admin", False)
    if not isinstance(admin, bool):
        return _invalid("admin", "is true or false")
    ip = await login_client_ip(request)
    throttled = not login_is_loopback(request)
    if throttled and (remaining := login_retry_after(ip, _time.monotonic())) > 0:
        wait = int(remaining) + 1
        refusal = error_response(
            "rate_limited",
            "Too many attempts. Try again shortly.",
            429,
            details={"retry_after": wait},
        )
        refusal.headers["Retry-After"] = str(wait)
        return refusal
    store = app_state.settings_store(request)
    password_hash = await store.password_hash() if store is not None else None
    agg = app_state.service(request.app)
    mk = resolve_master_key(request)
    if password_hash is None or not await two_step.is_two_step_on(agg, mk):
        return error_response(
            "sign_in_codes_needed",
            "Signing in with a password needs a sign-in password and sign-in codes. Set both up "
            "in Settings, Sign-in, on the web, or connect this phone with a QR code.",
            409,
        )
    # Both factors are verified whatever the other says, so the reply takes the same time for a
    # wrong password as for a wrong code: a guess learns nothing about either. The code is only
    # used up when the password was right (``consume=password_ok``), so a password guess never
    # spends a valid code.
    password_ok = await asyncio.to_thread(verify_password, body["password"], password_hash)
    code_ok = await two_step.check_sign_in_code(agg, mk, body["code"], consume=password_ok)
    accepted = password_ok and code_ok
    if not accepted:
        if throttled:
            record_login_failure(ip, _time.monotonic())
        return error_response("sign_in_failed", "Wrong password or code.", 401)
    if throttled:
        clear_login_failures(ip)
    key = await connect_phone.signed_in_phone_key(agg, admin=admin)
    logger.info("phone_signed_in", extra={"key_prefix": key.prefix, "admin": admin})
    return JSONResponse({"key": key.token, "scope": "admin" if admin else "write"})


@router.post("/settings/logout")
async def logout_post(request: Request) -> Any:
    """Sign out this browser only: its session stops working, even as a copied cookie.

    Other browsers stay signed in; "Sign out everywhere" is the separate emergency action
    (``DELETE /api/v1/settings/sessions``)."""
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


__all__ = [
    "_safe_next_path",
    "router",
    "start_session",
]
